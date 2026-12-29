"""The underwriter app's quotes (specs/workbench): each quote's current state in the form's
own tables, what was done to it in ``haute_activity``, and everything under one reference. The
Quotes page's list of references is ``_policy_list``'s.

A quote is identified by its reference and option. A new quote, a duplicate and a renewal take
the reference the underwriter keys, one nothing in use is under: option 1, or, where every quote
under it is archived, the option after them. An alternative, an MTA, a cancellation and a
renewal that continues its source's reference take that and the next option under it. So all that is
not archived under a reference was made from one quote, the one that took it (:func:`_origins`), and
is in terms, the periods of its policy in order: a continued renewal is in the term
after its source's. A quote is ``draft``, which takes saves, ``final``, which takes none until it is
reopened as a draft, or ``bound``, the policy as it was sold, one of a term's options, which takes
none until the bind is undone. One that will not be bound is closed, ``declined`` or
``not_taken_up``, holding what it held until it is reopened. An MTA or a
cancellation changes the policy from the version it is made of, its term's current one: it is
``quote``, which takes saves while that version stands as it was, and then ``actioned``, the
current version itself, which takes none until that is undone. A save writes the quote's rows
whole in one
transaction: a compare-and-swap on its ``quote_details`` row by its version, every other table's
rows deleted and inserted again, and its activity row. An amendment changes what a final
or a bound quote holds and leaves its stage as it is: with a new price it is written whole as a
save is, and one that keeps the price it has writes the cells changed and no others (``_amend``,
``_amend_check``). Each change names the version it was made
on and is refused, with nothing written, when the quote has moved on; each write carries an
operation key, bound to who sent it, the quote and what it does, so one repeated after its answer
was lost writes nothing more. What rests on a reference's other options or on a renewal of the quote
(binding, actioning, undoing, making a quote from another) is checked holding the reference's
option 1 row, so of two at once the second reads what the first wrote.
"""

from __future__ import annotations

import itertools
import json
import re
import unicodedata
import uuid
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any, Literal, NoReturn, get_args

from sqlalchemy import (
    ColumnElement,
    Connection,
    Engine,
    Row,
    and_,
    delete,
    false,
    func,
    insert,
    or_,
    select,
    union,
    update,
)
from sqlalchemy.exc import IntegrityError

from haute._logging import get_logger
from haute._quote_store._amend import Amended, Change, amended, write
from haute._quote_store._amend_check import (
    AmendmentAnswer,
    AmendmentCheck,
    PricedRows,
    checked,
)
from haute._quote_store._catalogue import read_columns
from haute._quote_store._held import (
    DroppedTable,
    all_held,
    dropped_tables,
    held_by_forms,
    opened_by,
)
from haute._quote_store._history import (
    EntryStep,
    KeptPremium,
    kept_charge,
    policy_steps,
    read_by_date,
    read_charge,
)
from haute._quote_store._policy_list import (
    POLICY_STATUSES,
    PolicyFilter,
    PolicyPage,
    PolicyRow,
    PolicySort,
    cursor_of,
    policy_page,
    policy_standings,
    read_cursor,
)
from haute._quote_store._rows import (
    KEPT_KEY,
    PricedTables,
    Rows,
    Values,
    cells,
    in_sheet_order,
    input_rows,
    opened,
    output_rows,
    rendered_outputs,
    sheet_numbered,
    version_inputs,
    with_charges,
    with_outputs,
)
from haute._quote_store._schema import (
    CLOSED_STAGES,
    LOCKED_STAGES,
    NAME_LENGTH,
    OPERATION_LENGTH,
    PRINCIPAL_LENGTH,
    REFERENCE_LENGTH,
    Outcome,
    Stage,
    StoreSchema,
)
from haute._quote_store._store import (
    QuoteLockedError,
    QuoteNotFoundError,
    QuoteNotReadyError,
    QuoteOutOfDateError,
    QuoteStoreChangedError,
    QuoteStoreError,
    QuoteStoreMismatchError,
    ReferenceTakenError,
    StaleQuoteError,
    StoreMisfit,
    WriteSupersededError,
    store_mismatch,
    writing,
)
from haute._workbench_change import (
    EntryCharge,
    Priced,
    Worked,
    dated_before,
    entry_of,
    work_out,
)
from haute._workbench_charge import summed
from haute._workbench_checks import (
    Check,
    check_text,
    day_text,
    quote_checks,
)
from haute._workbench_form import (
    CHANGE_DETAILS,
    CHANGE_NAMES,
    POLICY_DATES,
    PREVIOUS_KEY,
    QUOTE_DETAILS_AFTER_REFERENCE,
    QUOTE_DETAILS_CHECKED,
    QUOTE_DETAILS_FIXED_NAMES,
    QUOTE_DETAILS_NAME,
    QUOTE_OPTION,
    TRANSACTION_TYPE,
    VERSION_DETAILS,
    FormSpec,
    SchemaTable,
    TransactionType,
    as_dated,
    column_label,
    details_columns,
    entry_details,
    entry_type,
    kept_whole,
    managed_details,
    renewal_details,
    typed_on,
    untyped_inputs,
)
from haute._workbench_tables import quote_request, starting_value, unplaced_rows
from haute._workbench_transaction import (
    ENTRY_NAMES,
    FEE,
    FEE_CHARGED,
    OVERRIDE_REASON,
    PREMIUM_CHARGED,
    PREMIUM_OVERRIDE,
    REFUND_FEES,
    STARTING_RATES,
    TOTAL_CHARGED,
    TRANSACTION_NAME,
)
from haute._workbench_versions import entry_request
from haute._workbench_visibility import visibility

logger = get_logger(component="quote_store")

#: Every stage: a quote's in the order it goes through them, a change's, and a closed quote's.
STAGES: tuple[Stage, ...] = get_args(Stage)
#: The stages that take saves.
EDITED_STAGES: tuple[Stage, ...] = ("draft", "quote")
#: The stages that take an amendment, which leaves a quote at the stage it is at.
AMENDED_STAGES: tuple[Stage, ...] = ("final", "bound")
#: How a quote was made from another.
Relation = Literal["duplicate", "renewal", "alternative", "mta", "cancellation"]
#: Those of a quote always under its source's reference, as its next option.
UNDER_SOURCE: frozenset[Relation] = frozenset({"alternative", "mta", "cancellation"})
#: What a request uses the store for: the Quotes page's list and the people quotes are with,
#: which read ``quote_details`` alone, or one quote, which reads and writes every table.
StoreUse = Literal["list", "quote"]
#: What an activity row records.
Action = Literal[
    "created",
    "saved",
    "assigned",
    "archived",
    "restored",
    "finalised",
    "reopened",
    "bound",
    "actioned",
    "undone",
    "amended",
    "declined",
    "not_taken_up",
    "noted",
    "exported",
]

#: The quotes one page holds, unless asked for fewer; and the most it holds.
PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
#: The people an assignee is picked from, at most.
MAX_PEOPLE = 500
#: How often a load reads a quote again when it moved on while it was read.
READS = 3
# The reference is a Text under the form's own name: the dates and whole numbers of
# quote_details are among Haute's own columns after it.
_DATES = frozenset(name for name, kind in QUOTE_DETAILS_AFTER_REFERENCE if kind == "date")
_WHOLE = frozenset(name for name, kind in QUOTE_DETAILS_AFTER_REFERENCE if kind == "int")
_OPERATION = re.compile(rf"[A-Za-z0-9_-]{{8,{OPERATION_LENGTH}}}")
#: The option of a transaction's connection saying it found the store's tables as they were.
_TABLES_CHECKED = "haute_tables_checked"
#: What each action that moves a quote on says a person did, in the refusal of a change made on
#: the version before.
_DONE: dict[str, str] = {
    "created": "made it",
    "saved": "saved it",
    "assigned": "assigned it",
    "archived": "archived it",
    "restored": "restored it",
    "finalised": "marked it final",
    "reopened": "reopened it",
    "bound": "bound it",
    "actioned": "actioned it",
    "undone": "undid it",
    "amended": "amended it",
    "declined": "declined it",
    "not_taken_up": "marked it not taken up",
}
#: What each outcome says of a quote.
_CLOSED: dict[Outcome, str] = {"declined": "declined", "not_taken_up": "not taken up"}
#: What giving no reason for each outcome is refused with.
_UNREASONED: dict[Outcome, str] = {
    "declined": "Give a reason for declining it.",
    "not_taken_up": "Give a reason for marking it not taken up.",
}
#: What each keyed write but a creation is called, once the quote has moved on since it landed.
_WRITES: dict[str, str] = {
    "saved": "save",
    "bound": "bind",
    "actioned": "action",
    "undone": "undo",
    "amended": "amendment",
}


@dataclass(frozen=True, slots=True)
class Source:
    """The quote a new one is made from, and how."""

    reference: str
    option: int
    relation: Relation
    #: Which of the source's contents: its ``content_version`` as the quote was made, 0 for one
    #: made before that was kept. A creation of an MTA or a cancellation names the one its
    #: window was filled from; any other names none.
    content_version: int | None = None
    #: Asked of a renewal: under its source's reference, in the term after its source's.
    continues: bool = False

    @property
    def label(self) -> str:
        return identity_label(self.reference, self.option)

    @property
    def under(self) -> bool:
        """Whether what is made is under the source's reference, as its next option."""
        return self.continues or self.relation in UNDER_SOURCE


@dataclass(frozen=True, slots=True)
class PricedOutputs:
    """A save's pricing: the release that priced it and all that was priced of it."""

    release: str
    priced: Priced


@dataclass(frozen=True, slots=True)
class _MadeEntry:
    """A bound or actioned entry of a term: the day it took effect and what it charged, both None
    where its amounts do not count."""

    option: int
    effective: date
    premium: float | None
    fee: float | None
    #: Its premium was typed over the one worked out.
    overridden: bool


@dataclass(frozen=True, slots=True)
class AppQuote:
    """A quote as its ``quote_details`` row holds it, with what the versions of its reference's
    policy say of it, and who marked it final, bound or actioned it, closed it or archived it and
    when, read from its activity."""

    reference: str
    option: int
    #: The ``quote_details`` row, by column name: dates as ISO text, blanks left out.
    details: dict[str, Any]
    stage: Stage
    assignee: str
    archived: bool
    #: The version a change names: every write that changes the quote moves it on.
    version: int
    #: Its version when what it holds last changed; 0 for one written before that was kept.
    content_version: int
    saved_at: datetime
    saved_by: str
    #: The release whose pricing the output tables hold; None while unpriced.
    priced_release: str | None
    source: Source | None
    note: str
    note_by: str | None
    note_at: datetime | None
    #: Which of its reference's terms it is of, from 1.
    term: int
    #: The option of its term that is bound, itself among them; None while none is.
    bound_option: int | None
    #: The option its term stands at, bound or the newest actioned, itself among them; None while
    #: none is bound.
    current_option: int | None
    #: The option of the quote that took its reference, which it was made from: itself, or that of
    #: the first of those it comes from under it.
    start: int
    #: The option of another in use under its reference, which took it once this one and all that
    #: was under it with it were archived; None while none is.
    taken_by: int | None
    #: The quote its term was renewed from, by its reference and option, whichever option of the
    #: term it is and whatever change of it; None where no Renew made the term.
    renewed_from: tuple[str, int] | None
    #: The first day, as ISO text, the term before its own does not cover, as the form ends cover on
    #: its expiry, or its cancellation's: the earliest its own begins. None in the first term, and
    #: while that one has none bound.
    earliest_inception: str | None
    #: The option bound in the term after its own; None while none is.
    next_bound: int | None
    #: What was done since an MTA or a cancellation at quote was made that it would undo; None
    #: while it can still be actioned, and for any other quote.
    out_of_date: str | None
    final_by: str | None = None
    final_at: datetime | None = None
    #: Who bound or actioned it, and when.
    locked_by: str | None = None
    locked_at: datetime | None = None
    #: Who marked it declined or not taken up, when and why.
    closed_by: str | None = None
    closed_at: datetime | None = None
    closed_reason: str | None = None
    archived_by: str | None = None
    archived_at: datetime | None = None

    @property
    def label(self) -> str:
        """The quote as the app shows it: its reference and option, ``ABC-1/2``."""
        return identity_label(self.reference, self.option)

    @property
    def kind(self) -> TransactionType:
        """What it is: an option of its own, an MTA or a cancellation."""
        return entry_type(self.details.get(TRANSACTION_TYPE)) or "quote"

    @property
    def priced(self) -> bool:
        return self.priced_release is not None


@dataclass(frozen=True, slots=True)
class _Version:
    """A version of a term of a policy, a bound or an actioned option of it, as the rules of the
    reference's other options read it."""

    option: int
    stage: Stage
    content_version: int
    #: The first day its term does not cover while it is the current version.
    free: str | None


@dataclass(frozen=True, slots=True)
class _Origin:
    """Where an entry comes from: the option of the quote that took its reference
    (:attr:`AppQuote.start`), and what its own term, and that quote, were renewed from, each by
    reference and option, None where no Renew made it."""

    start: int
    renewed: tuple[str, int] | None
    start_renewed: tuple[str, int] | None


def _origins(entries: Iterable[Row[Any]]) -> dict[int, _Origin]:
    """Where each of the *entries* of one reference, in the order of their options, comes from, by
    its option. One is made under its source's reference by its relation, or, a renewal, by being in
    a term after the first; any other took the reference as it was made."""
    found: dict[int, _Origin] = {}
    for entry in entries:
        option, relation = int(entry.quote_option), entry.source_relation
        renewed = None
        if relation == "renewal":
            renewed = (entry.source_reference, int(entry.source_option))
        under = relation in UNDER_SOURCE or int(entry.term or 1) > 1
        source = found.get(int(entry.source_option or 0)) if under else None
        found[option] = (
            _Origin(option, renewed, renewed)
            if source is None
            else replace(source, renewed=renewed or source.renewed)
        )
    return found


def _first_in_use(entries: Iterable[Row[Any]]) -> Row[Any] | None:
    """The first of *entries* that is not archived; None while all are."""
    return next((entry for entry in entries if not entry.archived), None)


@dataclass(frozen=True, slots=True)
class _Policies:
    """What a quote's own row does not say of it: by reference and term, the versions of the
    policy in that term, in the order they came to be, which is their options', each made of the one
    before it, so the newest is the one no other was made of; by reference where each entry
    under it comes from; and by reference the first option not archived, each of which goes
    back to the one start."""

    versions: Mapping[tuple[str, int], Sequence[_Version]]
    origins: Mapping[str, Mapping[int, _Origin]]
    in_use: Mapping[str, int]

    def agree(self, quotes: Iterable[AppQuote]) -> bool:
        """Whether each of *quotes*, its row read by another statement, is at a stage of a version
        where these hold it as one: one bound, actioned or undone between the two is not."""
        return all(
            (quote.stage in LOCKED_STAGES)
            == any(
                version.option == quote.option
                for version in self.versions.get((quote.reference, quote.term), ())
            )
            for quote in quotes
        )


@dataclass(frozen=True, slots=True)
class OpenQuote:
    """A quote with what it holds, read together: its *rows* as the store holds them, by table
    name, but each of a numbered table under its number on the sheet, its values as on the sheets,
    its output tables as the pricing rendered them, their rows numbered so too (None while
    unpriced), each row that no longer fits the sheets, and what its last save worked out that it
    charges, None when that was nothing."""

    quote: AppQuote
    rows: Mapping[str, Rows]
    values: Values
    outputs: PricedTables | None
    dropped: list[str]
    charge: EntryCharge | None


@dataclass(frozen=True, slots=True)
class Amending:
    """A quote opened to amend, each row of its many-row tables saying which stored row it is
    (:data:`haute._quote_store._rows.ROW_KEY`), and the label of each MTA and cancellation at
    quote that amending it leaves out of date."""

    opened: OpenQuote
    leaves: list[str]


@dataclass(frozen=True, slots=True)
class Amendment:
    """An amendment worked out against the *rows* of *quote* and not yet written: the *work* of
    it, the values the quote holds as it is *stored* and as it would be *amended*, each to be
    priced as a save now would keep them, and each row that no longer fits the sheets, *dropped*
    by both."""

    quote: AppQuote
    rows: Mapping[str, Rows]
    work: Amended
    stored: Values
    amended: Values
    dropped: list[str]


@dataclass(frozen=True, slots=True)
class QuotePage:
    """One page of a list of quotes, and the cursor of the next when there is one."""

    quotes: list[AppQuote]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class RenewedTo:
    """A reference a policy was renewed to, in use as that renewal, and which of the policy's
    entries was, by its option."""

    reference: str
    source_option: int


@dataclass(frozen=True, slots=True)
class Policy:
    """A reference with everything under it: its *row* on the Quotes page, its *entries* in the
    order they were made, the *steps* of each and how many checks each saved as failing them is
    *failing*, both by its option, the option that *leads* it, and what it was renewed to."""

    row: PolicyRow
    entries: list[AppQuote]
    steps: Mapping[int, list[EntryStep]]
    failing: Mapping[int, int]
    leads: int
    renewed_to: list[RenewedTo]


@dataclass(frozen=True, slots=True)
class ActivityEntry:
    """One thing done to a quote: what, by whom and when, with what it carried."""

    action: Action
    actor: str
    at: datetime
    version: int | None
    assignee: str | None = None
    note: str | None = None
    reason: str | None = None
    priced_release: str | None = None
    #: What a save worked out that the quote charges; None where that was nothing.
    charge: EntryCharge | None = None
    #: An amendment's: what it changed, the premium and the fee it kept though they came to
    #: something else, what failed with it and why it had no price.
    changes: list[Change] = field(default_factory=list)
    kept: list[Change] = field(default_factory=list)
    fails: list[str] = field(default_factory=list)
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class RelatedQuote:
    """A quote this one was made from, or one made from it, and how."""

    reference: str
    option: int
    relation: Relation

    @property
    def label(self) -> str:
        return identity_label(self.reference, self.option)


@dataclass(frozen=True, slots=True)
class QuoteActivity:
    """What was done to a quote, the quote it was made from and those made from it."""

    entries: list[ActivityEntry]
    source: RelatedQuote | None
    derived: list[RelatedQuote]


def identity_label(reference: str, option: int) -> str:
    """A quote's reference and option as the app shows them: ``ABC-1/2``."""
    return f"{reference}/{option}"


def check_reference(reference: str | None) -> str:
    """*reference* as a new quote keeps it: trimmed, in Unicode's composed form (NFC), 1 to
    ``REFERENCE_LENGTH`` characters, no ``/``, which a label puts before the option, no control
    or format character, and not ``.`` or ``..``, which an address reads as folders. Two
    references are one only when they are the same, case included. Refused otherwise."""
    value = unicodedata.normalize("NFC", (reference or "").strip())
    if not value:
        raise QuoteStoreError("Key the quote's reference.")
    if len(value) > REFERENCE_LENGTH:
        raise QuoteStoreError(
            f"A reference is at most {REFERENCE_LENGTH} characters; this one has {len(value)}."
        )
    if "/" in value:
        raise QuoteStoreError("A reference holds no /, which the app puts before its option.")
    if value in (".", ".."):
        raise QuoteStoreError(
            "A reference is more than . or .., which an address reads as folders."
        )
    if any(unicodedata.category(character) in ("Cc", "Cf") for character in value):
        raise QuoteStoreError("A reference holds no control characters.")
    return value


def _detail_names(reference: str) -> frozenset[str]:
    """The names of an entry's details (:func:`haute._workbench_form.entry_details`) in a form
    naming the quote's reference *reference*."""
    return QUOTE_DETAILS_FIXED_NAMES | {reference, *ENTRY_NAMES}


def details_of(values: Values, reference: str) -> dict[str, Any]:
    """What *values* say of the entry (:func:`haute._workbench_form.entry_details`), by column
    name, blanks left out: the option, held as text as a cell is, read back as the whole number it
    is. *reference* is the form's name for the quote's reference, as in each function here that
    takes it."""
    names = _detail_names(reference)
    return {
        name: int(value) if name in _WHOLE and isinstance(value, str) else value
        for name, value in entry_details(values).items()
        if name in names and value is not None and value != ""
    }


def with_details(values: Values, details: Mapping[str, Any], reference: str) -> Values:
    """*values* saying *details* (by column name) of the entry, each in the table that holds it,
    the blanks left out and a row with them when none is left; what else
    ``transaction_details`` holds and every other table as they were."""
    names = _detail_names(reference)
    said = {
        name: _detail_cell(value)
        for name, value in details.items()
        if name in names and value is not None and value != ""
    }
    held = next(iter(values.get(TRANSACTION_NAME) or ()), {})
    rows = {
        QUOTE_DETAILS_NAME: {n: cell for n, cell in said.items() if n not in ENTRY_NAMES},
        TRANSACTION_NAME: {
            **{n: said[n] for n in ENTRY_NAMES if n in said},
            **{n: cell for n, cell in held.items() if n not in ENTRY_NAMES},
        },
    }
    return {
        **{table: each for table, each in values.items() if table not in rows},
        **{table: [row] for table, row in rows.items() if row},
    }


def without_app_details(values: Values, reference: str) -> Values:
    """*values* without the cells of the entry's details the app sets (``managed_details``):
    a reference, stage, assignee and the rest belong to the quote that has them, and are
    never read from what a page sends."""
    managed = managed_details(reference)
    return {
        table: [
            {n: cell for n, cell in row.items() if n not in managed or not kept_whole(table, n)}
            for row in rows
        ]
        for table, rows in values.items()
    }


def as_written(values: Values, managed: Mapping[str, Any], form: FormSpec) -> Values:
    """*values* as a write keeps and prices them: the cells the app sets left out, whatever a
    page sent, its *managed* details (:meth:`QuoteBook.managed`) set over the rest, a cancellation
    from inception dated as one (:func:`haute._workbench_form.as_dated`), and of what *form*'s
    quote charges the cells typed on an entry of its type alone."""
    typed = without_app_details(values, form.reference)
    details = as_dated({**details_of(typed, form.reference), **managed})
    written = with_details(typed, details, form.reference)
    return _with_own_charges(written, managed[TRANSACTION_TYPE], form)


def _with_own_charges(values: Values, kind: TransactionType, form: FormSpec) -> Values:
    """*values* with the ``transaction_details`` cells an underwriter types on an entry of *kind*
    (:func:`haute._workbench_form.typed_on`), and no other of Haute's: an amount another entry
    is charged, and one Haute works out, are never read from what a page sends. The project's own
    are as they were."""
    table = _transaction_table(form)
    rows = values.get(TRANSACTION_NAME)
    if rows is None:
        return values
    own = [
        {
            name: cell
            for name, cell in row.items()
            if (entries := typed_on(table, name)) is None or kind in entries
        }
        for row in rows
    ]
    return {**values, TRANSACTION_NAME: own}


def as_version(values: Values, held: Values, reference: str) -> Values:
    """What a cancellation holds of *values*, and an MTA starts with: its own
    ``transaction_details``, the project's columns among them, and everything else as *held*, the
    version it changes, holds it. An MTA made of what that version opens as would start with each
    default a sheet it hid shows once it shows (:func:`._rows.with_hidden_defaults`), which the
    policy does not hold, and be charged for it."""
    typed = details_of(values, reference)
    own = {name: typed.get(name) for name in CHANGE_DETAILS}
    return with_details(
        {**held, TRANSACTION_NAME: values.get(TRANSACTION_NAME) or []},
        {**details_of(held, reference), **own},
        reference,
    )


def _starting(values: Values, made: _Made, relation: Relation | None, form: FormSpec) -> Values:
    """*values* a new entry is made with, its ``transaction_details`` as it starts: with nothing the
    store's columns outside the form held of the one it was made from, and nothing that was typed
    over its premium, with the reason. An MTA, a cancellation and a renewal each start a
    transaction of their own, holding nothing else of that one's: the project's columns and a
    change's fee at their defaults, unless a cancellation's window gives the fee and whether it
    refunds those charged, and an MTA at :data:`STARTING_RATES`, unless its rates are given. An
    alternative and a duplicate hold the rest as what they were made from does."""
    if made.kind == "mta" and not details_of(values, form.reference).get("rates_basis"):
        details = {**details_of(values, form.reference), "rates_basis": STARTING_RATES}
        values = with_details(values, details, form.reference)
    sent = next(iter(values.get(TRANSACTION_NAME) or ()), {})
    if relation not in ("mta", "cancellation", "renewal"):
        left = {KEPT_KEY, PREMIUM_OVERRIDE, OVERRIDE_REASON}
        row = {name: cell for name, cell in sent.items() if name not in left}
        return {**values, TRANSACTION_NAME: [row]}
    typed = {*ENTRY_NAMES, *((FEE, REFUND_FEES) if relation == "cancellation" else ())}
    table = _transaction_table(form)
    starts = {column.name: starting_value(table, column, made.kind) for column in table.inputs}
    row = {
        **{name: cell for name, cell in starts.items() if cell is not None},
        **{name: cell for name, cell in sent.items() if name in typed},
    }
    return {**values, TRANSACTION_NAME: [row]}


def _change_columns(rows: Mapping[str, Rows]) -> dict[str, Any]:
    """The store's own columns of ``quote_details`` that hold what the entry's *rows* say in
    ``transaction_details`` of when it takes effect: what every write of the one writes too."""
    held = rows[TRANSACTION_NAME][0]
    return {
        "change_date": held["effective_date"],
        "change_from_inception": held["cancelled_from_inception"],
    }


def _transaction_table(form: FormSpec) -> SchemaTable:
    return next(table for table in form.data_schema.tables if table.name == TRANSACTION_NAME)


def _out_of_date(source: Source, versions: Sequence[_Version]) -> str | None:
    """What was done since a change was made of *source* that it would undo, by the *versions* of
    its term; None while *source* is the current one and holds what it held."""
    version = next((held for held in versions if held.option == source.option), None)
    if version is None:
        return f"{source.label} was undone since"
    if version is not versions[-1]:
        return f"{identity_label(source.reference, versions[-1].option)} was actioned since"
    if version.content_version != source.content_version:
        return f"{source.label} has changed since"
    return None


def _detail_cell(value: Any) -> Any:
    """A detail as a cell holds it: a whole number as its text; text and ticks as they are."""
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


def _day(moment: datetime) -> str:
    """The date of *moment* in UTC, as the store keeps its times, as its ISO text."""
    return moment.astimezone(UTC).date().isoformat()


def _check_operation(operation: str) -> None:
    if not _OPERATION.fullmatch(operation):
        raise QuoteStoreError(
            "A write's operation key is 8 to 64 letters, digits, dashes or underscores."
        )


def _check_principal(principal: str, what: str) -> str:
    value = principal.strip()
    if not value or len(value) > PRINCIPAL_LENGTH:
        raise QuoteStoreError(f"{what} is a name of 1 to {PRINCIPAL_LENGTH} characters.")
    return value


def _check_name(details: Mapping[str, Any]) -> None:
    name = details.get("quote_name")
    if isinstance(name, str) and len(name) > NAME_LENGTH:
        raise QuoteStoreError(
            f"A quote's name is at most {NAME_LENGTH} characters; this one has {len(name)}."
        )


def _server_key() -> str:
    """An operation key for a write the page names none for."""
    return f"server-{uuid.uuid4().hex}"


class QuoteBook:
    """The underwriter app's quotes on the store's database: *engine* holding *schema*, the
    tables of *form*, written by an app running Haute *haute_version*; *clock* gives the moment
    each write is stamped with. *misfits* are each way *environment*'s database does not fit
    the store as it opened, which refuse the uses that need them (:meth:`unfit`). Closing the
    book disposes of the engine."""

    def __init__(
        self,
        engine: Engine,
        schema: StoreSchema,
        form: FormSpec,
        *,
        haute_version: str | None,
        clock: Callable[[], datetime] | None = None,
        misfits: tuple[StoreMisfit, ...] = (),
        environment: str = "",
    ) -> None:
        self._engine = engine
        self._schema = schema
        self._form = form
        self.haute_version = haute_version or None
        self._clock = clock or (lambda: datetime.now(UTC))
        self._details = schema.details.table
        self._reference = schema.reference
        self._activity = schema.activity
        self.misfits = misfits
        self.environment = environment

    def unfit(self, use: StoreUse) -> tuple[StoreMisfit, ...]:
        """What of the database does not fit *use*: for the list, ``quote_details`` as it is
        read (its columns and constraints, and SELECT on it); for one quote, every misfit."""
        if use == "quote":
            return self.misfits
        return tuple(
            misfit
            for misfit in self.misfits
            if misfit.table == self._details.name and misfit.privilege in (None, "SELECT")
        )

    def mismatch(self, use: StoreUse) -> QuoteStoreMismatchError | None:
        """The refusal of *use* naming what of the database does not fit it; None when it fits."""
        unfit = self.unfit(use)
        return store_mismatch(unfit, self.environment) if unfit else None

    def _today(self) -> date:
        """The store's day, in UTC, as its other dates are."""
        return self._clock().astimezone(UTC).date()

    def now(self) -> datetime:
        """The moment a save is stamped with, read once before it is priced, so its request
        and its row hold the same one."""
        return self._clock()

    def close(self) -> None:
        self._engine.dispose()

    def __enter__(self) -> QuoteBook:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ── The details the app sets ───────────────────────────────────────────

    def managed(self, quote: AppQuote, *, at: datetime, actor: str) -> dict[str, Any]:
        """The details the app sets on a save of *quote* by *actor* at *at*, by name: its
        identity, what it is, who it is with, whether archived and its stage as it has them, what
        its type is not typed in empty, when it was made and by whom, its name as it was made,
        an MTA's or a cancellation's policy dates as the version it changes has them, that it is a
        renewal where its term was made with Renew (:func:`renewal_details`), when it was
        changed and by whom, and the Haute version the app runs."""
        kept = VERSION_DETAILS if quote.kind != "quote" else ("quote_name",)
        return {
            self._reference: quote.reference,
            QUOTE_OPTION: quote.option,
            "assignee": quote.assignee,
            "archived": quote.archived,
            "stage": quote.stage,
            **renewal_details(_renews(quote)),
            **self._stamped(quote.kind, at, actor),
            **{
                name: quote.details.get(name)
                # Named as it is made, a quote is never renamed.
                for name in ("created_date", "created_by", *kept)
            },
        }

    def _made(self, made: _Made, *, at: datetime, actor: str) -> dict[str, Any]:
        """The details the app sets on a new quote by *actor* at *at*, as :meth:`managed` sets a
        kept one's; its identity is its writer's to give."""
        version = made.version
        return {
            "assignee": actor,
            "archived": False,
            # The type quote starts at draft; an MTA or a cancellation, at the stage quote.
            "stage": "draft" if made.kind == "quote" else "quote",
            **renewal_details(made.renews),
            **self._stamped(made.kind, at, actor),
            "created_date": _day(at),
            "created_by": actor,
            **({} if version is None else {n: version.details.get(n) for n in VERSION_DETAILS}),
        }

    def _stamped(self, kind: TransactionType, at: datetime, actor: str) -> dict[str, Any]:
        return {
            TRANSACTION_TYPE: kind,
            **{
                name: None
                for table, name in untyped_inputs(self._form.data_schema, kind)
                if table == TRANSACTION_NAME and name in ENTRY_NAMES
            },
            "modified_date": _day(at),
            "modified_by": actor,
            "haute_version": self.haute_version,
        }

    def written(self, quote: AppQuote, values: Values, *, at: datetime, actor: str) -> Values:
        """*values* as a save of *quote* by *actor* at *at* keeps and prices them: the details the
        app sets over them (:meth:`managed`), and on a cancellation every input but its own of
        ``transaction_details`` (:func:`as_version`) as it holds it, which is as the
        version it cancels does. Refused for a change of a version holding a row the form no
        longer allows, as making one is."""
        if quote.kind != "quote":
            source = quote.source
            assert source is not None
            with self._engine.connect() as connection:
                rows = self._rows(connection, source.reference, source.option)
            self._refuse_unplaced(source.label, quote.kind, rows)
        if quote.kind == "cancellation":
            held = self.read(quote.reference, quote.option).values
            values = as_version(values, held, self._reference)
        return as_written(values, self.managed(quote, at=at, actor=actor), self._form)

    # ── Reading ───────────────────────────────────────────────────────────

    def get(self, reference: str, option: int) -> AppQuote:
        """The quote *reference*/*option*; :class:`QuoteNotFoundError` when the app keeps none."""
        with self._engine.connect() as connection:
            return self._get(connection, reference, option)

    def read(self, reference: str, option: int, *, keyed: bool = False) -> OpenQuote:
        """The quote with what it holds, read together: read again when it moved on while it
        was read, :data:`READS` times at most. With *keyed*, each row of a many-row table says
        which stored row it is."""
        for _ in range(READS):
            with self._engine.begin() as connection:
                opened = self._open(connection, reference, option, keyed=keyed)
                version = connection.execute(
                    select(self._details.c.quote_version).where(*self._is(reference, option))
                ).scalar_one_or_none()
            if version == opened.quote.version:
                return opened
        raise QuoteStoreError(
            f"{identity_label(reference, option)} kept changing while it was read: open it again."
        )

    def previous(self, reference: str, option: int, values: Values | None = None) -> dict[str, Any]:
        """The version of the policy the MTA or the cancellation *reference*/*option* changes, with
        what its term was charged, as a request holds it (:meth:`_version_held`), read from the
        store's rows, never from its sheets: refused for a quote that changes none, and while the
        one asked about is out of date. The day it takes effect is the one *values* say, as a save
        would keep them (:meth:`written`), or the one it was saved with. It is read again,
        :data:`READS` times at most, when what it reads changed while it was read."""
        for _ in range(READS):
            with self._engine.begin() as connection:
                quote = self._get(connection, reference, option)
                source = quote.source
                if quote.kind == "quote" or source is None:
                    raise QuoteStoreError(
                        f"{quote.label} changes no policy, so it has no previous version."
                    )
                _refuse_out_of_date(quote)
                said = (
                    quote.details
                    if values is None
                    else entry_details(quote_request(self._form, values))
                )
                inputs = self._inputs_of(connection, source.reference)
                held = self._version_held(connection, quote.kind, source, quote.term, said, inputs)
                # The version read is its term's last, so a write of any since says so here.
                if self._get(connection, reference, option).out_of_date is None:
                    return held
        raise QuoteStoreError(
            f"What {identity_label(reference, option)} changes kept changing while it was read: "
            "open it again."
        )

    def held(self, reference: str, option: int) -> dict[str, Any]:
        """All the database holds of the quote, whatever this app's form shows of it, for another
        app, whose store keeps none of it, to open by its own (:func:`._held.opened_by`): its
        ``rows`` by table (:func:`._held.held_by_forms`), those of a table the form has dropped
        among them where the app may read it; what the database calls the quote's ``reference``,
        and in ``keys`` the rows of each many-row table by; and as ``previous`` the version of the
        policy an MTA or a cancellation changes, as :meth:`previous` gives it but for each version's
        inputs, which are its rows. It is read again, :data:`READS` times at most, when it changed
        while it was read."""
        for _ in range(READS):
            with self._engine.begin() as connection:
                quote = self._get(connection, reference, option)
                dropped = dropped_tables(connection, self._schema, every=False)
                rows = partial(self._held_by_forms, connection, dropped)
                previous, source = None, quote.source
                if quote.kind != "quote" and source is not None:
                    _refuse_out_of_date(quote)
                    of = partial(rows, source.reference)
                    previous = self._version_held(
                        connection, quote.kind, source, quote.term, quote.details, of
                    )
                held = {
                    "reference": self._reference,
                    "keys": {
                        **{each.found.name: each.key for each in dropped if each.key},
                        **{each.form.name: each.index for each in self._schema.tables if each.many},
                    },
                    "rows": rows(reference, option),
                    "previous": previous,
                }
                if self._get(connection, reference, option) == quote:
                    return held
        raise QuoteStoreError(
            f"{identity_label(reference, option)} kept changing while it was read: open it again."
        )

    def opens(self, held: Mapping[str, Any]) -> tuple[Values, dict[str, Any] | None]:
        """What the sheets of this app's form hold of a quote another app's store *held*
        (:meth:`held`), and the version of the policy it changes, None for one that changes none:
        as this app would open them once that store's database had its form's tables."""
        return opened_by(self._form, held, self._engine.dialect.name)

    def _held_by_forms(
        self, connection: Connection, dropped: Sequence[DroppedTable], reference: str, option: int
    ) -> dict[str, Any]:
        """All the quote holds that another app's form can have, its rows of the tables *dropped*
        from this one's among them (:func:`._held.held_by_forms`)."""
        rows = self._rows(connection, reference, option)
        return held_by_forms(connection, self._schema, (reference, option), rows, dropped)

    def _inputs_of(self, connection: Connection, reference: str) -> Callable[[int], dict[str, Any]]:
        """By its option, the inputs of a version of *reference* as a request holds them
        (:func:`version_inputs`), as *connection* reads it."""
        return lambda option: version_inputs(self._form, self._rows(connection, reference, option))

    def _version_held(
        self,
        connection: Connection,
        kind: TransactionType,
        source: Source,
        term: int,
        details: Mapping[str, Any],
        inputs: Callable[[int], dict[str, Any]],
    ) -> dict[str, Any]:
        """The version of the policy that *source* names, an entry of *term*, as the request of a
        change of it, *kind*, whose details are *details*, holds it under ``haute_previous``
        (:class:`haute._workbench_form.ChangedVersion`): its *inputs*, given by its option, and what
        each entry of the term charged up to it, so all of it is the same once that change, or one
        after it, is actioned; and for an MTA dated before one of those, each version of the
        policy."""
        made = self._made_entries(connection, source, term)
        held: dict[str, Any] = {
            "inputs": inputs(source.option),
            "charges": self._term_charges(connection, source.reference, made),
        }
        if dated_before(kind, details, (entry.effective for entry in made)):
            held["versions"] = [
                {
                    "option": entry.option,
                    "from": entry.effective.isoformat(),
                    "overridden": entry.overridden,
                    "inputs": held["inputs"]
                    if entry.option == source.option
                    else inputs(entry.option),
                }
                for entry in made
            ]
        return held

    def _term_charges(
        self, connection: Connection, reference: str, made: Sequence[_MadeEntry]
    ) -> list[dict[str, Any]]:
        """What the term of *reference* was charged for each of the entries *made* of it, in order,
        as a request holds them (:class:`haute._workbench_form.TermEntry`). What an MTA dated before
        one made already charged is its own and that one's, as its save worked them out: where that
        is not known, it holds no amounts. The full-term premiums are those the last made was saved
        with, which shows every one of the term."""

        def by_date(entry: _MadeEntry) -> list[KeptPremium] | None:
            saved = self._charge_of_last_save(connection, reference, entry.option)
            return read_by_date(saved, identity_label(reference, entry.option))

        held: dict[int, dict[str, Any]] = {}
        latest = date.min
        for entry in made:
            own: dict[str, Any] = {"option": entry.option, "from": entry.effective.isoformat()}
            held[entry.option] = own
            moved: list[tuple[int, float]] | None = []
            if entry.effective < latest and not entry.overridden:
                kept = by_date(entry)
                if kept is None:
                    moved = None
                else:
                    moved = [(each.option, each.charged) for each in kept if each.option]
            latest = max(latest, entry.effective)
            if entry.premium is None or moved is None:
                continue
            own[PREMIUM_CHARGED] = summed((entry.premium, *(-amount for _, amount in moved)))
            own[FEE_CHARGED] = entry.fee
            for option, amount in moved:
                later = held.get(option, {})
                if PREMIUM_CHARGED in later:
                    later[PREMIUM_CHARGED] = summed((later[PREMIUM_CHARGED], amount))
        # A quote no MTA was made of is priced at what it charged, so says no more.
        if len(made) > 1:
            last = made[-1]
            for line in by_date(last) or ():
                full_term = {"full_term_before": line.before, "full_term_after": line.after}
                held.get(line.option or last.option, {}).update(full_term)
        return list(held.values())

    def _made_entries(self, connection: Connection, source: Source, term: int) -> list[_MadeEntry]:
        """Each bound and actioned entry of *term*, in order, to the one *source* names. A change
        is made only of the version its term stands at, and is given an option after it, so they
        are actioned in option order."""
        reference = source.reference
        details, amounts = self._details, self._schema.by_name(TRANSACTION_NAME).table
        names = (PREMIUM_CHARGED, FEE_CHARGED, TOTAL_CHARGED, PREMIUM_OVERRIDE)
        entries = connection.execute(
            select(
                details.c.quote_option,
                details.c.source_relation,
                details.c.inception_date,
                details.c.change_date,
            )
            .where(
                details.c[self._reference] == reference,
                details.c.stage.in_(LOCKED_STAGES),
                func.coalesce(details.c.term, 1) == term,
                details.c.quote_option <= source.option,
            )
            .order_by(details.c.quote_option)
        ).all()
        # By a statement of its own, as every read beside a quote's row is (:meth:`_policies`).
        charged = {
            int(row.quote_option): row._mapping
            for row in connection.execute(
                select(amounts.c.quote_option, *(amounts.c[name] for name in names)).where(
                    amounts.c[self._reference] == reference,
                    amounts.c.quote_option.in_([int(entry.quote_option) for entry in entries]),
                )
            )
        }
        made = []
        for entry in entries:
            option = int(entry.quote_option)
            changes = entry.source_relation in ("mta", "cancellation")
            held = charged.get(option)
            counted = held if held is not None and held[TOTAL_CHARGED] is not None else None
            made.append(
                _MadeEntry(
                    option,
                    entry.change_date if changes else entry.inception_date,
                    None if counted is None else counted[PREMIUM_CHARGED],
                    None if counted is None else counted[FEE_CHARGED],
                    held is not None and held[PREMIUM_OVERRIDE] is not None,
                )
            )
        return made

    def _request(
        self,
        connection: Connection,
        kind: TransactionType,
        source: Source | None,
        term: int,
        written: Values,
    ) -> dict[str, Any]:
        """The request of a quote, *kind*, holding *written*: a change's with the version *source*
        names, an entry of *term*, as *connection* reads it."""
        if kind == "quote":
            return entry_request(self._form, written, None)
        assert source is not None
        details = entry_details(quote_request(self._form, written))
        inputs = self._inputs_of(connection, source.reference)
        previous = self._version_held(connection, kind, source, term, details, inputs)
        return entry_request(self._form, written, previous)

    def _worked(
        self, kind: TransactionType, request: Mapping[str, Any], priced: Priced | None
    ) -> Worked | None:
        """What a quote, *kind*, of *request* and *priced* charges; None for one unpriced, but for
        a cancellation, which nothing prices."""
        if kind == "cancellation":
            priced = Priced({})
        return None if priced is None else work_out(entry_of(self._form, request), priced)

    def _open(
        self,
        connection: Connection,
        reference: str,
        option: int,
        *,
        keyed: bool = False,
    ) -> OpenQuote:
        """The quote with what it holds, as *connection* reads it."""
        quote = self._get(connection, reference, option)
        rows = self._rows(connection, reference, option)
        values, dropped = opened(self._form, rows, self._schema.kept, keyed=keyed)
        rows = sheet_numbered(self._form, rows)
        outputs = rendered_outputs(self._form, rows) if quote.priced else None
        charge = self._last_charge(connection, reference, option)
        return OpenQuote(quote, rows, values, outputs, dropped, charge)

    def _last_charge(
        self, connection: Connection, reference: str, option: int
    ) -> EntryCharge | None:
        """What the write that last priced the quote worked out that it charges; None when it was
        saved unpriced."""
        kept = self._charge_of_last_save(connection, reference, option)
        return read_charge(kept, identity_label(reference, option))

    def _charge_of_last_save(
        self, connection: Connection, reference: str, option: int
    ) -> str | None:
        """The ``charge`` the quote's last save kept, or an amendment since that gave it a new
        price, as it is stored: None when it was saved unpriced, or by an earlier Haute, which
        keeps none and leaves the amounts of the save before as they are."""
        activity = self._activity
        return connection.execute(
            select(activity.c.charge)
            .where(
                activity.c[self._reference] == reference,
                activity.c.quote_option == option,
                or_(
                    activity.c.action.in_(("created", "saved")),
                    activity.c.charge.is_not(None),
                ),
            )
            .order_by(activity.c.activity_id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def _check_tables(self, connection: Connection) -> None:
        """Refuse (:class:`QuoteStoreChangedError`) when a table no longer holds the columns it
        held as the store opened, each of the type it was: a quote's rows would be read as what
        they no longer hold, and written again so, or without the values of a column added
        since. Every read of a quote's rows (:meth:`_rows`) asks it first, and every write that
        makes them from none it read; a transaction asks the database once."""
        if connection.get_execution_options().get(_TABLES_CHECKED):
            return
        held = self._schema.held
        found = read_columns(connection, self._schema.metadata.schema, held)
        changed = next((name for name in held if found.get(name) != held[name]), None)
        if changed is not None:
            raise QuoteStoreChangedError(
                f"The quote store's table {changed} changed since the app opened it: open the "
                "quote again."
            )
        connection.execution_options(**{_TABLES_CHECKED: True})

    def _is(self, reference: str, option: int) -> list[ColumnElement[bool]]:
        return [
            self._details.c[self._reference] == reference,
            self._details.c.quote_option == option,
        ]

    def _get(self, connection: Connection, reference: str, option: int) -> AppQuote:
        row = connection.execute(
            select(self._details).where(*self._is(reference, option))
        ).one_or_none()
        if row is None:
            raise QuoteNotFoundError(f"The app keeps no quote {identity_label(reference, option)}.")
        quote = self._quote(row, self._policies(connection, [reference]))
        extras: dict[str, Any] = {}
        if quote.stage in ("final", "bound", "not_taken_up"):
            last = self._last(connection, reference, option, "finalised")
            if last is not None:
                extras.update(final_by=last.actor, final_at=last.occurred_at)
        if quote.stage in LOCKED_STAGES:
            last = self._last(connection, reference, option, quote.stage)
            if last is not None:
                extras.update(locked_by=last.actor, locked_at=last.occurred_at)
        if quote.stage in CLOSED_STAGES:
            last = self._last(connection, reference, option, quote.stage)
            if last is not None:
                extras.update(
                    closed_by=last.actor, closed_at=last.occurred_at, closed_reason=last.reason
                )
        if quote.archived:
            last = self._last(connection, reference, option, "archived")
            if last is not None:
                extras.update(archived_by=last.actor, archived_at=last.occurred_at)
        return _replaced(quote, extras)

    def _policies(self, connection: Connection, references: Collection[str]) -> _Policies:
        """What the entries under each of *references* say of each other. Read by a statement of
        its own, never beside a quote's row: a SQL Server whose reads lock would hold the row as
        it waited for its sibling, and a write of the reference wait the other way round."""
        details = self._details
        reference = details.c[self._reference]
        held = connection.execute(
            select(
                reference,
                *self._origin_columns(),
                details.c.stage,
                details.c.archived,
                details.c.content_version,
                details.c.expiry_date,
                details.c.change_date,
            )
            .where(reference.in_(sorted(references)))
            .order_by(reference, details.c.quote_option)
        ).all()
        versions: dict[tuple[str, int], list[_Version]] = {}
        for row in held:
            if row.stage not in LOCKED_STAGES:
                continue
            free = row.change_date
            if row.source_relation != "cancellation":
                expiry = row.expiry_date
                free = None if expiry is None else self._form.first_day_after(expiry)
            versions.setdefault((row[0], int(row.term or 1)), []).append(
                _Version(
                    option=int(row.quote_option),
                    stage=row.stage,
                    content_version=int(row.content_version or 0),
                    free=None if free is None else free.isoformat(),
                )
            )
        entries = {of: list(rows) for of, rows in itertools.groupby(held, key=lambda row: row[0])}
        return _Policies(
            versions,
            {of: _origins(rows) for of, rows in entries.items()},
            {
                of: int(used.quote_option)
                for of, rows in entries.items()
                if (used := _first_in_use(rows)) is not None
            },
        )

    def _origin_columns(self) -> list[Any]:
        """The columns :func:`_origins` reads of an entry."""
        names = (QUOTE_OPTION, "term", "source_reference", "source_option", "source_relation")
        return [self._details.c[name] for name in names]

    def _last(
        self, connection: Connection, reference: str, option: int, action: str
    ) -> Row[Any] | None:
        activity = self._activity
        return connection.execute(
            select(activity)
            .where(
                activity.c[self._reference] == reference,
                activity.c.quote_option == option,
                activity.c.action == action,
            )
            .order_by(activity.c.activity_id.desc())
            .limit(1)
        ).one_or_none()

    def _quote(self, row: Row[Any], policies: _Policies) -> AppQuote:
        """*row* as the quote it is, with what its reference's *policies* say of it."""
        mapping = row._mapping
        reference, option = mapping[self._reference], int(mapping["quote_option"])
        term = int(mapping["term"] or 1)
        origins, used = policies.origins[reference], policies.in_use.get(reference)
        origin = origins[option]
        taken = None if used is None or origins[used].start == origin.start else used
        # The versions are of what is in use, so none of them is of a quote it was taken from.
        before, held, after = (
            () if taken is not None else policies.versions.get((reference, at), ())
            for at in (term - 1, term, term + 1)
        )
        contents = int(mapping["content_version"] or 0)
        relation = mapping["source_relation"]
        said = {
            **{name: mapping[name] for name, _ in details_columns(self._reference)},
            # What its transaction_details says of it, from what this row holds of that.
            TRANSACTION_TYPE: relation if relation in CHANGE_NAMES else "quote",
            "effective_date": mapping["change_date"],
            "cancelled_from_inception": mapping["change_from_inception"],
        }
        details = {
            name: value.isoformat() if isinstance(value, date) else value
            for name, value in said.items()
            if value is not None
        }
        source = None
        if mapping["source_reference"] is not None and mapping["source_option"] is not None:
            source = Source(
                mapping["source_reference"],
                int(mapping["source_option"]),
                mapping["source_relation"],
                int(mapping["source_version"] or 0),
            )
        # What an entry at quote was made of says when it can take effect; a version, and an
        # option, when a change of it can.
        changed = source if mapping["stage"] == "quote" else None
        return AppQuote(
            reference=reference,
            option=option,
            details=details,
            stage=mapping["stage"],
            assignee=mapping["assignee"],
            archived=bool(mapping["archived"]),
            version=int(mapping["quote_version"]),
            content_version=contents,
            saved_at=mapping["saved_at"],
            saved_by=mapping["saved_by"],
            priced_release=mapping["priced_release"],
            source=source,
            note=mapping["handover_note"] or "",
            note_by=mapping["note_by"],
            note_at=mapping["note_at"],
            term=term,
            bound_option=next((v.option for v in held if v.stage == "bound"), None),
            current_option=held[-1].option if held else None,
            start=origin.start,
            taken_by=taken,
            renewed_from=origin.renewed,
            earliest_inception=before[-1].free if before else None,
            next_bound=next((v.option for v in after if v.stage == "bound"), None),
            out_of_date=None if changed is None else _out_of_date(changed, held),
        )

    def _whole(self, connection: Connection, reference: str, option: int) -> dict[str, Any]:
        """All the quote holds, as the history keeps it (:func:`._held.all_held`): refused where
        some of it may not be read, as the write it is kept before would leave that kept nowhere."""
        dropped = dropped_tables(connection, self._schema)
        rows = self._rows(connection, reference, option)
        return {"held": all_held(connection, self._schema, (reference, option), rows, dropped)}

    def _rows(self, connection: Connection, reference: str, option: int) -> dict[str, Rows]:
        """Every form table's rows of the quote, by table name, in the columns this store reads
        and writes, a many-row table's in the order of its sheet (:func:`in_sheet_order`), which
        all that reads them goes by."""
        self._check_tables(connection)
        rows: dict[str, Rows] = {}
        for stored in self._schema.tables:
            table = stored.table
            query = select(table).where(
                table.c[self._reference] == reference, table.c.quote_option == option
            )
            held = [dict(row._mapping) for row in connection.execute(query)]
            rows[stored.form.name] = in_sheet_order(stored.form, held)
        return rows

    def page(
        self, *, stages: Sequence[Stage] = (), cursor: str | None = None, limit: int = PAGE_SIZE
    ) -> QuotePage:
        """A page of the quotes not archived, of *stages* alone when given, newest saved first,
        from *cursor* (the page before's ``next_cursor``). Read again, :data:`READS` times at
        most, when a quote on it was bound, actioned or undone while it was read."""
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise QuoteStoreError(f"A page holds 1 to {MAX_PAGE_SIZE} quotes.")
        held = self._details.c
        order = (held.saved_at, held[self._reference], held.quote_option)
        # archived takes no null, and SQL Server takes no IS beside a bit: = on every engine.
        query = select(self._details).where(held.archived == false())
        if stages:
            query = query.where(held.stage.in_(stages))
        if cursor is not None:
            saved, reference, option = read_cursor(cursor, datetime, str, int)
            query = query.where(
                or_(
                    held.saved_at < saved,
                    and_(held.saved_at == saved, order[1] < reference),
                    and_(held.saved_at == saved, order[1] == reference, order[2] < option),
                )
            )
        query = query.order_by(*(column.desc() for column in order)).limit(limit + 1)
        for _ in range(READS):
            with self._engine.connect() as connection:
                rows = connection.execute(query).all()
                references = {row._mapping[self._reference] for row in rows}
                policies = self._policies(connection, references)
            quotes = [self._quote(row, policies) for row in rows[:limit]]
            if policies.agree(quotes):
                last = rows[limit - 1]._mapping if len(rows) > limit else None
                return QuotePage(
                    quotes=quotes,
                    next_cursor=None if last is None else cursor_of(*(last[c] for c in order)),
                )
        raise QuoteStoreError("The quotes kept changing while they were read: open the page again.")

    def policies(
        self,
        *,
        actor: str,
        statuses: Collection[PolicyFilter] = POLICY_STATUSES,
        search: str = "",
        assignee: str | None = None,
        sort: PolicySort = "saved",
        cursor: str | None = None,
        limit: int = PAGE_SIZE,
    ) -> PolicyPage:
        """A page of the references at *statuses* for *actor*, each once, every one but those
        archived whole unless given, with one entry matching every word of *search* in its
        reference (``ABC-1/2`` that option alone), name, insured or broker whatever their case,
        and with one in progress *assignee* has when given, in *sort*'s order, from *cursor* (the
        page before's ``next_cursor``). Read again, :data:`READS` times at most, when an entry of
        it was changed while it was read."""
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise QuoteStoreError(f"A page holds 1 to {MAX_PAGE_SIZE} policies.")
        today = self._today()
        for _ in range(READS):
            with self._engine.connect() as connection:
                page = policy_page(
                    connection,
                    self._details,
                    self._reference,
                    today,
                    actor=actor,
                    statuses=statuses,
                    search=search,
                    assignee=assignee,
                    sort=sort,
                    cursor=cursor,
                    limit=limit,
                )
            if page is not None:
                return page
        raise QuoteStoreError("The quotes kept changing while they were read: try again.")

    def policy(self, reference: str) -> Policy:
        """Everything under *reference* (:class:`Policy`). Read again, :data:`READS` times at
        most, when an entry of it was changed or made while it was read: every change of one moves
        its version on, so those the last statement finds, as the first did, are of entries that
        stood still for all between."""
        details = self._details
        today = self._today()
        entries_of = details.c[self._reference] == reference
        for _ in range(READS):
            with self._engine.connect() as connection:
                found = policy_standings(connection, details, self._reference, reference, today)
                entries = self._entries(connection, reference)
                steps = policy_steps(
                    connection,
                    self._activity,
                    self._schema.by_name(TRANSACTION_NAME).table,
                    self._reference,
                    reference,
                    entries,
                )
                # Counted for those alone, by the rules of the form running.
                failing = {
                    entry.option: len(self._failed(self._rows(connection, reference, entry.option)))
                    for entry in entries
                    if entry.details.get(QUOTE_DETAILS_CHECKED) is False
                }
                renewed = self._renewed_to(connection, reference)
                entries = [_locked_as(entry, steps[entry.option]) for entry in entries]
                versions = {
                    int(held.quote_option): int(held.quote_version)
                    for held in connection.execute(
                        select(details.c.quote_option, details.c.quote_version).where(entries_of)
                    )
                }
            if found is None:
                raise QuoteNotFoundError(f"The app keeps nothing under the reference {reference}.")
            row, standings = found
            if versions == {option: stands.version for option, stands in standings.items()}:
                return Policy(
                    row=row,
                    entries=entries,
                    steps=steps,
                    failing=failing,
                    leads=next(option for option, stands in standings.items() if stands.leads),
                    renewed_to=[RenewedTo(used[0], option) for option, used in renewed],
                )
        raise QuoteStoreError("The policy kept changing while it was read: open it again.")

    def activity(self, reference: str, option: int) -> QuoteActivity:
        """What was done to the quote in order, the quote it was made from and those made
        from it."""
        activity = self._activity
        details = self._details
        with self._engine.connect() as connection:
            quote = self._get(connection, reference, option)
            entries = [
                ActivityEntry(
                    action=row.action,
                    actor=row.actor,
                    at=row.occurred_at,
                    version=row.quote_version,
                    assignee=row.assignee,
                    note=row.note,
                    reason=row.reason,
                    priced_release=row.priced_release,
                    charge=read_charge(row.charge, quote.label),
                    **_changes_kept(row.changes),
                )
                for row in connection.execute(
                    select(activity)
                    .where(
                        activity.c[self._reference] == reference,
                        activity.c.quote_option == option,
                    )
                    .order_by(activity.c.activity_id)
                )
            ]
            derived = [
                RelatedQuote(
                    row._mapping[self._reference], int(row.quote_option), row.source_relation
                )
                for row in connection.execute(
                    select(
                        details.c[self._reference],
                        details.c.quote_option,
                        details.c.source_relation,
                    )
                    .where(
                        details.c.source_reference == reference,
                        details.c.source_option == option,
                    )
                    .order_by(details.c[self._reference], details.c.quote_option)
                )
            ]
        source = (
            None
            if quote.source is None
            else RelatedQuote(quote.source.reference, quote.source.option, quote.source.relation)
        )
        return QuoteActivity(entries=entries, source=source, derived=derived)

    def people(self) -> list[str]:
        """Everyone a quote is with, or was made, saved or changed by, in order; at most
        :data:`MAX_PEOPLE`."""
        details = self._details
        named = union(
            *(
                select(details.c[name].label("who"))
                for name in ("assignee", "created_by", "modified_by", "saved_by")
            )
        ).subquery()
        with self._engine.connect() as connection:
            return list(
                connection.execute(
                    select(named.c.who)
                    .where(named.c.who.is_not(None))
                    .order_by(named.c.who)
                    .limit(MAX_PEOPLE)
                ).scalars()
            )

    # ── Repeated writes ───────────────────────────────────────────────────

    def replayed(
        self,
        operation: str,
        actor: str,
        action: Action,
        reference: str | None = None,
        option: int | None = None,
    ) -> OpenQuote | None:
        """The quote the write under *operation*'s key wrote, with what it holds, when that
        write landed; None when it did not. A creation answers the quote it made as it stands;
        any other write whose quote has moved on since is :class:`WriteSupersededError`. The
        key of another person, another quote or another kind of write is refused."""
        _check_operation(operation)
        for _ in range(READS):
            with self._engine.connect() as connection:
                quote = self._replayed(connection, operation, actor, action, reference, option)
            if quote is None:
                return None
            opened = self.read(quote.reference, quote.option)
            # A write moved on past while it was read is looked up again, and so superseded.
            if action == "created" or opened.quote.version == quote.version:
                return opened
        raise QuoteStoreError("The quote kept changing while it was read: open it again.")

    def _replayed(
        self,
        connection: Connection,
        operation: str,
        actor: str,
        action: Action,
        reference: str | None,
        option: int | None,
    ) -> AppQuote | None:
        activity = self._activity
        row = connection.execute(
            select(activity).where(activity.c.operation_key == operation)
        ).one_or_none()
        if row is None:
            return None
        if (
            row.actor != actor
            or row.action != action
            or (
                reference is not None
                and (row._mapping[self._reference], row.quote_option) != (reference, option)
            )
        ):
            raise QuoteStoreError(
                "This write's operation key was used for another write: make it again."
            )
        quote = self._get(connection, row._mapping[self._reference], int(row.quote_option))
        if action != "created" and row.quote_version != quote.version:
            newest = connection.execute(
                select(activity.c.actor, activity.c.occurred_at)
                .where(
                    activity.c[self._reference] == quote.reference,
                    activity.c.quote_option == quote.option,
                    activity.c.quote_version.is_not(None),
                    # An export names the version it was made of, and changed nothing.
                    activity.c.action != "exported",
                )
                .order_by(activity.c.activity_id.desc())
                .limit(1)
            ).one()
            raise WriteSupersededError(
                f"Your {_WRITES[action]} of {quote.label} landed at {row.occurred_at:%H:%M} UTC; "
                f"{newest.actor} changed it at {newest.occurred_at:%H:%M} UTC since. Open the "
                "newest to go on.",
                landed_at=row.occurred_at,
                changed_by=newest.actor,
                changed_at=newest.occurred_at,
            )
        return quote

    # ── Writing ───────────────────────────────────────────────────────────

    def create(
        self,
        *,
        operation: str,
        actor: str,
        values: Values,
        at: datetime,
        reference: str | None,
        source: Source | None = None,
    ) -> OpenQuote:
        """A new quote, unpriced, with *actor*, its details from *values* with the app's set
        over them, written at *at*, with what it holds as written; made from *source* when
        given. An MTA and a cancellation take of *values* what is typed of the entry itself, and
        the rest of the version they change (:func:`as_version`). An alternative, an MTA, a
        cancellation and a renewal that continues take their source's reference and the next
        option under it and name no *reference*; any other quote takes *reference*
        (:func:`check_reference`), refused (:class:`ReferenceTakenError`) while a quote under it is
        not archived, and option 1, or the one after those that are. What *source* can be made
        into goes by its stage and the versions of its policy (:meth:`_made_of`). Repeated with
        *operation*'s key, it answers the quote that key made as it stands and writes nothing."""
        _check_operation(operation)
        actor = _check_principal(actor, "Who makes a quote")
        under_source = source is not None and source.under
        if source is not None and source.continues and source.relation != "renewal":
            raise QuoteStoreError("Nothing but a renewal continues its source's reference.")
        if under_source and reference is not None:
            raise QuoteStoreError("It takes the reference of the quote it is made from: name none.")
        keyed = None if under_source else check_reference(reference)
        _check_name(details_of(without_app_details(values, self._reference), self._reference))
        try:
            if keyed is not None:
                # Before the source is held: two quotes each made under the other's reference
                # would each hold one and wait for the other.
                with self._engine.connect() as connection:
                    self._refuse_taken(connection, keyed)
            with writing(self._engine) as connection:
                if source is not None:
                    # Both rest on what their source was renewed from (:meth:`_refuse_undone`).
                    renewal = source.relation in ("alternative", "renewal")
                    self._hold(connection, source.reference, source.option, renewal=renewal)
                done = self._replayed(connection, operation, actor, "created", None, None)
                if done is None:
                    return self._insert(connection, operation, actor, values, at, keyed, source)
        except (IntegrityError, ReferenceTakenError):
            # Another creation of the same reference or option, or of the same key, came first:
            # its key is looked up again once it has landed, so a copy of this creation that
            # committed after the checks above is answered as the quote it made, never as a
            # reference another quote holds.
            again = self.replayed(operation, actor, "created")
            if again is not None:
                return again
            if keyed is not None:
                with self._engine.connect() as connection:
                    self._refuse_taken(connection, keyed)
            raise
        # The key made its quote already: it is answered as it stands, and nothing is written.
        return self.read(done.reference, done.option)

    def _insert(
        self,
        connection: Connection,
        operation: str,
        actor: str,
        values: Values,
        at: datetime,
        keyed: str | None,
        source: Source | None,
    ) -> OpenQuote:
        """The new quote written on *connection*, which holds its source's reference when it
        has one: under *keyed*, which nothing in use is under, or, keyed none, under its source's
        reference, and the next option. A change of a policy is refused, naming each, when a check
        of its date, its reason or its fee fails."""
        self._check_tables(connection)
        new = _Made("quote", None, 1, renews=False)
        made = new if source is None else self._made_of(connection, source)
        relation = None if source is None else source.relation
        source = made.source
        if keyed is None:
            assert source is not None
            reference = source.reference
            option = self._next_option(connection, reference)
        elif self._hold_one(connection, keyed):
            # Taken before: held, so that nothing under it comes back into use beside this one.
            self._refuse_taken(connection, keyed)
            reference = keyed
            option = self._next_option(connection, reference)
        else:
            reference = keyed
            option = 1
        managed = {
            **self._made(made, at=at, actor=actor),
            self._reference: reference,
            QUOTE_OPTION: option,
        }
        if made.held is not None:
            values = as_version(values, made.held, self._reference)
        written = as_written(_starting(values, made, relation, self._form), managed, self._form)
        rows = input_rows(self._form, written, (reference, option), self._schema.kept, made.policy)
        if made.version is not None:
            self._refuse_misdated(made.kind, made.version, rows)
        worked = None
        if made.kind == "cancellation":
            request = self._request(connection, made.kind, source, made.term, written)
            worked = self._worked(made.kind, request, None)
        rows = with_charges(rows, None if worked is None else worked.charges)
        details = rows.pop(QUOTE_DETAILS_NAME)[0]
        connection.execute(
            insert(self._details).values(
                **details,
                **self._store_only(managed),
                quote_version=1,
                content_version=1,
                saved_at=at,
                saved_by=actor,
                priced_release=None,
                source_reference=None if source is None else source.reference,
                source_option=None if source is None else source.option,
                source_relation=None if source is None else source.relation,
                source_version=None if source is None else source.content_version,
                term=made.term,
                **_change_columns(rows),
            )
        )
        self._write_rows(connection, rows)
        self._set_validation(connection, reference, option)
        self._record(
            connection,
            operation,
            reference,
            option,
            1,
            at,
            actor,
            "created",
            charge=kept_charge(worked, self.haute_version),
        )
        return self._open(connection, reference, option)

    def save(
        self,
        reference: str,
        option: int,
        *,
        operation: str,
        version: int,
        actor: str,
        values: Values,
        priced: PricedOutputs | None,
        at: datetime,
    ) -> OpenQuote:
        """The quote saved over *version* at *at*, with what it holds as written: its rows
        written whole from *values* as :meth:`written` keeps them and from *priced*'s document, or
        none of the output tables when unpriced, with what it charges as worked out here
        (:meth:`_worked`), whatever the page showed. Refused with nothing written when the quote has
        moved past *version*, takes no saves at its stage or is archived, or is out of date, so what
        an MTA was priced from is what the version it changes holds as it is saved; repeated with
        *operation*'s key, it answers what that key wrote and writes nothing more."""
        _check_operation(operation)
        actor = _check_principal(actor, "Who saves a quote")
        current = self.get(reference, option)
        managed = self.managed(current, at=at, actor=actor)
        written = self.written(current, values, at=at, actor=actor)
        try:
            with self._changing(reference, option) as connection:
                # The rows are made for the tables as they are now, which a kept value names.
                self._check_tables(connection)
                if current.kind != "quote":
                    # As its policy stands now its reference is held.
                    current = self._get(connection, reference, option)
                    if current.version != version or current.archived:
                        raise _NotMovedError
                    _refuse_out_of_date(current)
                rows, worked = self._as_priced(connection, current, written, priced)
                self._put(
                    connection,
                    current,
                    version,
                    rows,
                    {
                        **self._store_only(managed),
                        "saved_at": at,
                        "saved_by": actor,
                        "priced_release": None if priced is None else priced.release,
                    },
                    EDITED_STAGES,
                )
                self._record(
                    connection,
                    operation,
                    reference,
                    option,
                    version + 1,
                    at,
                    actor,
                    "saved",
                    priced_release=None if priced is None else priced.release,
                    charge=kept_charge(worked, self.haute_version),
                )
                return self._open(connection, reference, option)
        except IntegrityError:
            # The key's first write came first, as one save sent twice at once does.
            done = self.replayed(operation, actor, "saved", reference, option)
            if done is not None:
                return done
            raise
        except _NotMovedError:
            pass
        # Nothing was written: the key may have landed meanwhile; otherwise say why the quote
        # took no save.
        done = self.replayed(operation, actor, "saved", reference, option)
        if done is not None:
            return done
        self._refuse_change(reference, option, version, "save")
        raise QuoteStoreError(
            f"{identity_label(reference, option)} took no save over version {version}: open it "
            "again."
        )

    def _as_priced(
        self,
        connection: Connection,
        quote: AppQuote,
        written: Values,
        priced: PricedOutputs | None,
    ) -> tuple[dict[str, Rows], Worked | None]:
        """Every table's rows of *quote* holding *written*, as they are written whole: with the
        outputs of *priced*'s document, none of them when it is unpriced, and with what it charges,
        which is answered too, as worked out here (:meth:`_worked`)."""
        identity = (quote.reference, quote.option)
        document = None if priced is None else priced.priced.document
        request = self._request(connection, quote.kind, quote.source, quote.term, written)
        policy = request[PREVIOUS_KEY]["inputs"] if quote.kind == "mta" else None
        rows = with_outputs(
            self._form,
            {
                **input_rows(self._form, written, identity, self._schema.kept, policy),
                **output_rows(self._form, document, identity),
            },
            document,
        )
        worked = self._worked(quote.kind, request, None if priced is None else priced.priced)
        return with_charges(rows, None if worked is None else worked.charges), worked

    def _put(
        self,
        connection: Connection,
        quote: AppQuote,
        version: int,
        rows: Mapping[str, Rows],
        stamped: Mapping[str, Any],
        stages: Sequence[Stage],
    ) -> None:
        """*rows*, every table's, written whole over *version* of *quote*, its ``quote_details``
        *stamped* too, with whether they pass the checks of its form: :class:`_NotMovedError`, with
        nothing written, when it has moved past *version*, is archived or is at none of
        *stages*."""
        held = dict(rows)
        details = held.pop(QUOTE_DETAILS_NAME)[0]
        moved = connection.execute(
            update(self._details)
            .where(
                *self._is(quote.reference, quote.option),
                self._details.c.quote_version == version,
                self._details.c.stage.in_(stages),
                self._details.c.archived == false(),
            )
            .values(
                **{n: value for n, value in details.items() if n not in self._schema.identity},
                **stamped,
                quote_version=self._details.c.quote_version + 1,
                content_version=self._details.c.quote_version + 1,
                **_change_columns(held),
            )
        )
        if moved.rowcount != 1:
            raise _NotMovedError
        self._replace_rows(connection, quote.reference, quote.option, held)
        self._set_validation(connection, quote.reference, quote.option)

    def _refuse_change(self, reference: str, option: int, version: int, what: str) -> None:
        """Raise why the quote took no *what* over *version*: it is gone, moved on, archived,
        bound, actioned, closed or final."""
        with self._engine.connect() as connection:
            quote = self._get(connection, reference, option)
            if quote.version != version:
                last = connection.execute(
                    select(
                        self._activity.c.actor,
                        self._activity.c.action,
                        self._activity.c.occurred_at,
                    )
                    .where(
                        self._activity.c[self._reference] == reference,
                        self._activity.c.quote_option == option,
                        self._activity.c.quote_version == quote.version,
                        self._activity.c.action != "exported",
                    )
                    .order_by(self._activity.c.activity_id.desc())
                    .limit(1)
                ).one_or_none()
                # A later release than this one may have done what this one has no words for.
                said = (
                    ""
                    if last is None
                    else f": {last.actor} {_DONE.get(last.action, 'changed it')} at "
                    f"{last.occurred_at:%H:%M} UTC on {last.occurred_at:%d %b %Y}"
                )
                raise StaleQuoteError(f"{quote.label} has changed since you opened it{said}.")
        if quote.archived:
            raise QuoteLockedError(f"{quote.label} is archived: restore it to change it.")
        if quote.stage in LOCKED_STAGES and what in (
            "save",
            "archived",
            "reopened",
            *CLOSED_STAGES,
        ):
            raise QuoteLockedError(
                f"{quote.label} is {quote.stage}: undo that, giving a reason, to change it."
            )
        if what in ("save", "finalised", "bound", *CLOSED_STAGES):
            _refuse_closed(quote)
        if quote.stage == "final" and what == "save":
            raise QuoteLockedError(
                f"{quote.label} is final: reopen it, giving a reason, to change it."
            )

    def _store_only(self, managed: Mapping[str, Any]) -> dict[str, Any]:
        """The details the app sets that no request holds, as the row holds them."""
        return {
            "stage": managed["stage"],
            "assignee": managed["assignee"],
            "archived": managed["archived"],
            "modified_date": date.fromisoformat(managed["modified_date"]),
            "modified_by": managed["modified_by"],
            "haute_version": managed["haute_version"],
        }

    def _write_rows(self, connection: Connection, rows: Mapping[str, Rows]) -> None:
        for stored in self._schema.tables:
            held = rows.get(stored.form.name)
            if held:
                connection.execute(insert(stored.table), list(held))

    def _replace_rows(
        self, connection: Connection, reference: str, option: int, rows: Mapping[str, Rows]
    ) -> None:
        for stored in self._schema.tables:
            if stored.form.name == QUOTE_DETAILS_NAME:
                continue
            table = stored.table
            connection.execute(
                delete(table).where(
                    table.c[self._reference] == reference, table.c.quote_option == option
                )
            )
        self._write_rows(connection, rows)

    def _record(
        self,
        connection: Connection,
        operation: str,
        reference: str,
        option: int,
        version: int | None,
        at: datetime,
        actor: str,
        action: Action,
        **carried: Any,
    ) -> None:
        connection.execute(
            insert(self._activity).values(
                operation_key=operation,
                **{self._reference: reference},
                quote_option=option,
                quote_version=version,
                occurred_at=at,
                actor=actor,
                action=action,
                **carried,
            )
        )

    def _refuse_taken(self, connection: Connection, reference: str) -> None:
        """Refuse a new quote *reference* while one under it is not archived, naming the first."""
        held = connection.execute(
            select(self._details.c[self._reference], self._details.c.quote_option)
            .where(
                self._details.c[self._reference] == reference,
                self._details.c.archived == false(),
            )
            .order_by(self._details.c.quote_option.asc())
            .limit(1)
        ).one_or_none()
        if held is not None:
            label = identity_label(held._mapping[self._reference], int(held.quote_option))
            raise ReferenceTakenError(
                f"{label} already holds the reference {reference}: open it, or create an "
                "alternative of it.",
                reference=held._mapping[self._reference],
                option=int(held.quote_option),
                label=label,
            )

    @contextmanager
    def _changing(
        self, reference: str, option: int, *, renewal: bool = False
    ) -> Iterator[Connection]:
        """A write transaction on the quote, holding its reference from its start, and with
        *renewal* the one it was renewed from (:meth:`_hold`). Every write of a quote the store
        keeps goes through here."""
        with writing(self._engine) as connection:
            self._hold(connection, reference, option, renewal=renewal)
            yield connection

    def _hold(
        self, connection: Connection, reference: str, option: int, *, renewal: bool = False
    ) -> None:
        """Hold *reference* for the transaction, by its option 1 row: another write of the
        reference waits until this one ends, and then reads what it wrote. Held before anything
        of the reference is written or a rule read, so that no two writes each hold a row the
        other reads. Refused, naming the quote asked for, *option*'s, when there is none.

        With *renewal*, the reference this one was renewed from is held too, for a rule that reads
        both (:meth:`_refuse_undone`), and before it, as an Undo holds the one renewed while it
        reads what it was renewed to. Which it is is read holding neither, as nothing changes what
        a quote was made from. A creation holds the reference it takes again after its source's, so
        two at once can each hold what the other waits for: the database ends one, to be run
        again."""
        if renewal:
            for earlier, _ in self._renewals(connection, reference, option):
                if earlier != reference:
                    self._hold_one(connection, earlier)
        if not self._hold_one(connection, reference):
            raise QuoteNotFoundError(f"The app keeps no quote {identity_label(reference, option)}.")

    def _hold_one(self, connection: Connection, reference: str) -> bool:
        held = connection.execute(
            update(self._details)
            .where(*self._is(reference, 1))
            .values(quote_version=self._details.c.quote_version)
        )
        return bool(held.rowcount == 1)

    def _renewals(
        self, connection: Connection, reference: str, option: int
    ) -> dict[tuple[str, int], str]:
        """The quotes that *option* of *reference* rests on as a renewal, by their reference and
        option, each with what was renewed from it: its own term, said as the option, and the quote
        that took its reference, whatever its term, said as the reference. An
        Undo of any is refused while the quote is in use (:meth:`_refuse_undo`)."""
        details = self._details
        entries = connection.execute(
            select(*self._origin_columns())
            .where(details.c[self._reference] == reference)
            .order_by(details.c.quote_option)
        )
        origin = _origins(entries).get(option)
        found: dict[tuple[str, int], str] = {}
        if origin is not None:
            for source, renewed in (
                (origin.renewed, identity_label(reference, option)),
                (origin.start_renewed, reference),
            ):
                if source is not None:
                    found.setdefault(source, renewed)
        return found

    def _renewed_to(
        self, connection: Connection, reference: str, option: int | None = None
    ) -> list[tuple[int, Row[Any]]]:
        """What the entries of *reference*, or its *option* alone, were renewed to under another
        reference: for each that is in use, by its reference, the option renewed and the first entry
        that is, itself or one made from it.

        The references are found from the index of sources alone, and only their
        rows are read. One statement asking both reads every quote of a small table on SQL
        Server, and where reads lock, two references undone at once each wait for the other."""
        details = self._details
        under = details.c[self._reference]
        made = select(under).where(details.c.source_reference == reference, under != reference)
        if option is not None:
            made = made.where(details.c.source_option == option)
        references: Sequence[str] = connection.execute(made).scalars().all()
        if not references:
            return []
        rows = connection.execute(
            select(under, *self._origin_columns(), details.c.stage, details.c.archived)
            .where(under.in_(references))
            .order_by(under, details.c.quote_option)
        ).all()
        found: list[tuple[int, Row[Any]]] = []
        for _, held in itertools.groupby(rows, key=lambda row: row[0]):
            entries = list(held)
            used = _first_in_use(entries)
            if used is None:
                continue
            renewed = _origins(entries)[int(used.quote_option)].start_renewed
            if renewed is not None and renewed[0] == reference and option in (None, renewed[1]):
                found.append((renewed[1], used))
        return found

    def _refuse_undone(self, connection: Connection, quote: AppQuote) -> None:
        """Refuse a way on for *quote*, its reference held with the one that was renewed from,
        while something it rests on as a renewal (:meth:`_renewals`) is a change of a policy that
        was undone since, which could not be renewed now."""
        for source, renewed in self._renewals(connection, quote.reference, quote.option).items():
            stage = connection.execute(
                select(self._details.c.stage).where(*self._is(*source))
            ).scalar_one_or_none()
            if stage == "quote":
                label = identity_label(*source)
                raise QuoteLockedError(
                    f"{renewed} was renewed from {label}, which was undone since: action {label} "
                    "first."
                )

    def _made_of(self, connection: Connection, source: Source) -> _Made:
        """What a quote made from *source*, its reference held, is, or why it is not made, by the
        stage of the quote it names and the versions of that one's policy."""
        quote = self._get(connection, source.reference, source.option)
        if source.under and quote.taken_by is not None:
            so = f"nothing more is made under it from {quote.label}"
            raise _taken_since(quote, quote.taken_by, so)
        if source.relation in ("mta", "cancellation"):
            return self._change_of(connection, quote, source)
        if quote.kind == "cancellation" and source.relation != "renewal":
            raise QuoteLockedError(
                f"{quote.label} is a cancellation: nothing but a renewal is made from it."
            )
        if source.relation == "alternative" and quote.stage == "quote":
            # Another MTA of the same version of the policy, holding what this one does.
            _refuse_out_of_date(quote)
            assert quote.source is not None
            rows = self._rows(connection, quote.source.reference, quote.source.option)
            self._refuse_unplaced(quote.source.label, "mta", rows)
            policy = version_inputs(self._form, rows)
            return _Made(
                "mta", quote.source, quote.term, _renews(quote), version=quote, policy=policy
            )
        if source.relation == "alternative":
            if quote.bound_option is not None:
                bound = identity_label(quote.reference, quote.bound_option)
                raise QuoteLockedError(f"{bound} is bound, so its term takes no alternative.")
        if source.relation == "renewal":
            if quote.stage == "quote":
                raise QuoteLockedError(f"Action {quote.label} before renewing it.")
            self._refuse_not_current(quote, f"renew it rather than {quote.label}")
        if source.relation in ("alternative", "renewal"):
            self._refuse_undone(connection, quote)
        term = quote.term if source.relation == "alternative" else 1
        if source.continues:
            term = quote.term + 1
            if quote.next_bound is not None:
                bound = identity_label(quote.reference, quote.next_bound)
                raise QuoteLockedError(
                    f"{bound} is bound for the next term: renew it rather than {quote.label}."
                )
        renews = source.relation == "renewal" or (source.under and _renews(quote))
        return _Made("quote", replace(source, content_version=quote.content_version), term, renews)

    def _change_of(self, connection: Connection, quote: AppQuote, source: Source) -> _Made:
        """The MTA or the cancellation *source* asks for of *quote*: refused unless *quote* is its
        term's current version, still as the window *source* was filled in was filled from it,
        and is no cancellation, and when it holds a row the form no longer allows."""
        kind: TransactionType = "mta" if source.relation == "mta" else "cancellation"
        said = CHANGE_NAMES[kind]
        if quote.current_option is None:
            raise QuoteLockedError(f"Bind {quote.label} before making {said} of it.")
        self._refuse_not_current(quote, f"make {said} of it rather than of {quote.label}")
        if quote.kind == "cancellation":
            raise QuoteLockedError(
                f"{quote.label} cancels the policy, which takes no other change until that is "
                "undone."
            )
        if quote.content_version != source.content_version:
            raise StaleQuoteError(
                f"{quote.label} has changed since you opened it: open it again to make {said} of "
                "it as it stands."
            )
        rows = self._rows(connection, quote.reference, quote.option)
        self._refuse_unplaced(quote.label, kind, rows)
        held, _ = cells(self._form, rows, self._schema.kept, whole=True)
        policy = version_inputs(self._form, rows) if kind == "mta" else None
        return _Made(kind, source, quote.term, _renews(quote), quote, held, policy)

    def _refuse_unplaced(
        self, version: str, kind: TransactionType, rows: Mapping[str, Rows]
    ) -> None:
        """Refuse a change, *kind*, of *version* while that, whose stored rows are *rows*, holds one
        the form no longer allows (:func:`haute._workbench_tables.unplaced_rows`): the change's own
        is on no sheet, so it would be priced, and kept, without it."""
        unplaced = unplaced_rows(self._form, version_inputs(self._form, rows), kind)
        if unplaced:
            raise QuoteNotReadyError(
                f"{version} holds {', '.join(unplaced)}, which the form no longer allows: "
                f"{CHANGE_NAMES[kind]} of it would take that off the policy."
            )

    def _refuse_not_current(self, quote: AppQuote, instead: str) -> None:
        """Refuse what only the current version of a term takes, once *quote*'s has one that is
        not *quote*, saying what to do *instead*."""
        if quote.current_option is None or quote.current_option == quote.option:
            return
        current = identity_label(quote.reference, quote.current_option)
        stands = "bound" if quote.current_option == quote.bound_option else "actioned"
        raise QuoteLockedError(f"{current} is {stands}: {instead}.")

    def _refuse_misdated(
        self,
        kind: TransactionType,
        version: AppQuote,
        rows: Mapping[str, Rows],
    ) -> None:
        """Refuse a change of *version*, its new *rows*, whose date, rates, reason or, on a
        cancellation, fee fails a check: what its window asks for, which nothing else would hold
        it to before it is actioned."""
        table = _transaction_table(self._form)
        checks = [
            check
            for check in self._failed(rows)
            if check.table == TRANSACTION_NAME
            and (kind == "cancellation" or check.column in CHANGE_DETAILS)
            and kind in (typed_on(table, check.column) or ())
        ]
        failing = [check_text(self._form, check) for check in checks]
        if failing:
            said = CHANGE_NAMES[kind]
            raise QuoteNotReadyError(
                f"{said[0].upper()}{said[1:]} of {version.label} cannot be made yet: "
                + "; ".join(failing)
                + ".",
                failing=failing,
            )

    def _next_option(self, connection: Connection, reference: str) -> int:
        """The next option under *reference*, held, so two alternatives made at once take
        two."""
        highest: int = connection.execute(
            select(func.max(self._details.c.quote_option)).where(
                self._details.c[self._reference] == reference
            )
        ).scalar_one()
        return int(highest) + 1

    # ── Changing ──────────────────────────────────────────────────────────

    def assign(
        self, reference: str, option: int, *, version: int, actor: str, assignee: str
    ) -> AppQuote:
        """Put the quote with *assignee*."""
        assignee = _check_principal(assignee, "Who a quote is with")
        return self._change(
            reference,
            option,
            version,
            actor,
            "assigned",
            {"assignee": assignee},
            archived=False,
            carried={"assignee": assignee},
        )

    def archive(self, reference: str, option: int, *, version: int, actor: str) -> AppQuote:
        """Take a quote not bound, or a change at quote, out of the lists in use; it opens read
        only until restored."""
        return self._change(
            reference,
            option,
            version,
            actor,
            "archived",
            {"archived": True},
            archived=False,
            stages=("draft", "final", "quote", *CLOSED_STAGES),
        )

    def restore(self, reference: str, option: int, *, version: int, actor: str) -> AppQuote:
        """Bring an archived quote back at the stage it had, but not one resting on a quote undone
        since, nor one whose reference was taken since (:meth:`_refuse_restore`)."""
        return self._change(
            reference,
            option,
            version,
            actor,
            "restored",
            {"archived": False},
            archived=True,
            refuse=self._refuse_restore,
            renewal=True,
        )

    def open_entries(self, reference: str) -> list[int]:
        """The option of each entry under *reference* that is not archived: what archiving the
        reference whole archives (:meth:`archive_reference`)."""
        with self._engine.connect() as connection:
            entries = self._entries(connection, reference)
        if not entries:
            raise QuoteNotFoundError(f"The app keeps nothing under the reference {reference}.")
        return [entry.option for entry in entries if not entry.archived]

    def archive_reference(self, reference: str, *, version: int, actor: str) -> dict[int, int]:
        """Archive every entry under *reference* not archived, all of them or none: each one's
        version after, by its option. Refused when anything under it has changed since it was
        listed at *version* (:attr:`PolicyRow.version`): the reference may be another quote's by
        now. Only a draft is archived so: refused while an entry is past Draft and not closed, and
        with no draft among them."""
        actor = _check_principal(actor, "Who changes a quote")
        at = self._clock()
        with self._changing(reference, 1) as connection:
            under = self._entries(connection, reference)
            entries = [entry for entry in under if not entry.archived]
            if not entries:
                raise QuoteLockedError(f"{reference} is archived already.")
            if sum(entry.version for entry in under) != version:
                raise StaleQuoteError(f"{reference} has changed since it was listed.")
            stands = next((e for e in entries if e.stage not in ("draft", *CLOSED_STAGES)), None)
            if stands is None and all(entry.stage != "draft" for entry in entries):
                stands = entries[0]
            if stands is not None:
                raise QuoteLockedError(
                    f"Only a draft can be archived: {stands.label} is "
                    f"{stands.stage.replace('_', ' ')}."
                )
            return self._set_archived(connection, entries, True, at, actor)

    def restore_reference(
        self, reference: str, *, versions: Mapping[int, int], actor: str
    ) -> dict[int, int]:
        """Bring back the entries of *reference* that *versions* names by option, archived at
        those versions, all of them or none, each as :meth:`restore` does: each one's version
        after, by its option."""
        actor = _check_principal(actor, "Who changes a quote")
        at = self._clock()
        # Any of them says what those that belong together were renewed from.
        with self._changing(reference, min(versions, default=1), renewal=True) as connection:
            entries = [
                entry for entry in self._entries(connection, reference) if entry.option in versions
            ]
            if _versions(entry for entry in entries if entry.archived) != dict(versions):
                raise StaleQuoteError(
                    f"{reference} has changed since it was archived: open it to restore it."
                )
            for entry in entries:
                self._refuse_restore(connection, entry)
                if entry.start != entries[0].start:
                    raise QuoteLockedError(
                        f"{entries[0].label} and {entry.label} had the reference {reference} one "
                        "after the other: restore one of them."
                    )
            return self._set_archived(connection, entries, False, at, actor)

    def _entries(self, connection: Connection, reference: str) -> list[AppQuote]:
        """Every entry under *reference*, in the order they were made."""
        details = self._details
        rows = connection.execute(
            select(details)
            .where(details.c[self._reference] == reference)
            .order_by(details.c.quote_option)
        ).all()
        policies = self._policies(connection, [reference])
        return [self._quote(row, policies) for row in rows]

    def _set_archived(
        self,
        connection: Connection,
        entries: Iterable[AppQuote],
        archived: bool,
        at: datetime,
        actor: str,
    ) -> dict[int, int]:
        """*entries*, read holding their reference, archived or restored, each with its activity
        row: each one's version after, by its option."""
        made: dict[int, int] = {}
        for entry in entries:
            moved = self._swap(
                connection,
                entry.reference,
                entry.option,
                entry.version,
                at,
                actor,
                "archived" if archived else "restored",
                {"archived": archived},
                archived=not archived,
            )
            if not moved:
                raise StaleQuoteError(f"{entry.label} has changed since it was read: try again.")
            made[entry.option] = entry.version + 1
        return made

    def _refuse_restore(self, connection: Connection, quote: AppQuote) -> None:
        """Refuse to restore *quote*, its reference held and the one it was renewed from: any while
        another quote has taken its reference; an MTA
        or a cancellation while the version it changes is neither bound nor actioned; and an option
        renewed from a change undone since. Undo leaves nothing resting on what it
        undoes, and this brings nothing back to."""
        if quote.taken_by is not None:
            raise _taken_since(quote, quote.taken_by, f"{quote.label} stays archived")
        if quote.kind == "quote":
            self._refuse_undone(connection, quote)
            return
        source = quote.source
        versions = self._policies(connection, [quote.reference]).versions
        held = versions.get((quote.reference, quote.term), ())
        if source is not None and all(version.option != source.option for version in held):
            raise QuoteLockedError(
                f"{quote.label} changes {source.label}, which was undone since: it can be restored "
                f"once {source.label} is the policy again."
            )

    def reopen(
        self, reference: str, option: int, *, version: int, actor: str, reason: str
    ) -> AppQuote:
        """Take a final or a closed quote back to draft, giving *reason*; its next save
        overwrites what was offered."""
        reason = reason.strip()
        if not reason:
            raise QuoteStoreError("Give a reason for reopening it.")
        return self._change(
            reference,
            option,
            version,
            actor,
            "reopened",
            {"stage": "draft"},
            archived=False,
            stages=("final", *CLOSED_STAGES),
            carried={"reason": reason},
        )

    def record_outcome(
        self,
        reference: str,
        option: int,
        *,
        outcome: Outcome,
        version: int,
        actor: str,
        reason: str,
    ) -> AppQuote:
        """Close a quote that will not be bound, giving *reason*: ``declined``, a draft or a final
        one, or ``not_taken_up``, a final one, as a draft was never offered. It holds what it held,
        nothing priced or checked, until it is reopened."""
        reason = reason.strip()
        if not reason:
            raise QuoteStoreError(_UNREASONED[outcome])
        return self._change(
            reference,
            option,
            version,
            actor,
            outcome,
            {"stage": outcome},
            archived=False,
            stages=("draft", "final") if outcome == "declined" else ("final",),
            carried={"reason": reason},
        )

    def bind(
        self, reference: str, option: int, *, operation: str, version: int, actor: str
    ) -> AppQuote:
        """Make a final quote the bound one of its term, holding what it holds: nothing is
        priced or checked again. It needs its policy dates and its amounts, that no other option of
        the term is bound, that the term before it is and has ended by then, and that what it was
        renewed from still stands (:meth:`_refuse_bind`). Repeated with *operation*'s key, it
        writes nothing more."""
        return self._change(
            reference,
            option,
            version,
            actor,
            "bound",
            {"stage": "bound"},
            archived=False,
            stages=("final",),
            operation=operation,
            refuse=self._refuse_bind,
            renewal=True,
        )

    def action(
        self,
        reference: str,
        option: int,
        *,
        operation: str,
        version: int,
        actor: str,
        release: str,
    ) -> AppQuote:
        """Make an MTA or a cancellation at quote the policy's current version, holding what it was
        last saved with: nothing is priced again. It must be in date, pass every check of its
        form and, an MTA, be priced on *release*, the release running. Repeated with
        *operation*'s key, it writes nothing more."""

        def refuse(connection: Connection, quote: AppQuote) -> None:
            _refuse_out_of_date(quote)
            self._refuse_unready(connection, quote, release, "actioning", "actioned")

        return self._change(
            reference,
            option,
            version,
            actor,
            "actioned",
            {"stage": "actioned"},
            archived=False,
            stages=("quote",),
            operation=operation,
            refuse=refuse,
        )

    def undo(
        self,
        reference: str,
        option: int,
        *,
        operation: str,
        version: int,
        actor: str,
        reason: str,
    ) -> AppQuote:
        """Take a bound quote back to final, or an actioned change back to quote, holding what it
        held, giving *reason*: refused while a change or a renewal rests on it
        (:meth:`_refuse_undo`). It can then be saved as something else, so the history keeps
        every row it held. Repeated with *operation*'s key, it writes nothing more."""
        reason = reason.strip()
        if not reason:
            raise QuoteStoreError("Give a reason for undoing it.")
        option_of_its_own = self.get(reference, option).kind == "quote"
        return self._change(
            reference,
            option,
            version,
            actor,
            "undone",
            {"stage": "final" if option_of_its_own else "quote"},
            archived=False,
            stages=("bound",) if option_of_its_own else ("actioned",),
            carried={"reason": reason},
            operation=operation,
            refuse=self._refuse_undo,
            keeping=True,
        )

    def amending(self, reference: str, option: int) -> Amending:
        """The quote opened to amend (:class:`Amending`), refused when it takes no
        amendment (:meth:`_refuse_amend`)."""
        opened = self.read(reference, option, keyed=True)
        quote = opened.quote
        self._refuse_amend(quote)
        details = self._details
        with self._engine.connect() as connection:
            options: Iterable[Any] = connection.execute(
                select(details.c.quote_option)
                .where(
                    details.c[self._reference] == reference,
                    details.c.source_option == option,
                    details.c.source_relation.in_(tuple(CHANGE_NAMES)),
                    details.c.stage == "quote",
                    details.c.archived == false(),
                    # One out of date already is left as it is.
                    func.coalesce(details.c.source_version, 0) == quote.content_version,
                )
                .order_by(details.c.quote_option)
            ).scalars()
            return Amending(opened, [identity_label(reference, int(at)) for at in options])

    def amendment(
        self,
        reference: str,
        option: int,
        *,
        version: int,
        values: Values,
        actor: str,
        at: datetime,
    ) -> Amendment:
        """What the amendment *values*, from the sheets the quote was opened to amend on, makes
        of it by *actor* at *at*, with nothing written. Refused as :meth:`amend` refuses it
        whatever it is priced at, so nothing it would refuse so is priced."""
        try:
            with self._engine.begin() as connection:
                work = self._amendment(connection, reference, option, version, values, actor, at)
                now = connection.execute(
                    select(self._details.c.quote_version).where(*self._is(reference, option))
                ).scalar_one_or_none()
            if now != version:
                raise _NotMovedError
        except _NotMovedError:
            self._refuse_amendment(reference, option, version)
        return work

    def amend(
        self,
        reference: str,
        option: int,
        *,
        operation: str,
        version: int,
        actor: str,
        values: Values,
        changes: Sequence[Change],
        amended: PricedOutputs | str,
        stored: PricedOutputs | str,
        at: datetime,
        answer: AmendmentAnswer | None = None,
    ) -> OpenQuote | AmendmentCheck:
        """The quote amended over *version* at *at*, with what it holds after, at the stage it is
        at: *values*' *changes*, which :meth:`amendment` answered, and what they do to its price
        (:func:`haute._quote_store._amend_check.checked`). *amended* and *stored* are its values
        priced as they would be amended and as they are, or why each has no price. Given its new
        price, it is written whole as a save is, but for who saved it; keeping the one it has, the
        cells changed and no other. What is asked about first is answered instead, with nothing
        written, until *answer* answers it. Refused with nothing written when the quote takes no
        amendment, or not this one, or its changes are not those that were priced. Repeated with
        *operation*'s key, it writes nothing more."""
        _check_operation(operation)
        actor = _check_principal(actor, "Who amends a quote")
        try:
            with self._changing(reference, option) as connection:
                done = self._replayed(connection, operation, actor, "amended", reference, option)
                if done is not None:
                    return self._open(connection, reference, option)
                asked = self._amendment(connection, reference, option, version, values, actor, at)
                if asked.work.changes != list(changes):
                    raise _NotMovedError
                quote = asked.quote
                new, worked = self._repriced(connection, quote, asked.amended, amended)
                check = checked(
                    self._form,
                    quote.label,
                    quote.stage == "final",
                    asked.work,
                    asked.dropped,
                    PricedRows(asked.rows, self._failed(asked.rows)),
                    new,
                    self._repriced(connection, quote, asked.stored, stored)[0],
                )
                way = check.way(answer)
                if way is None:
                    return check
                reason = None if answer is None else answer.reason.strip()
                if reason == "":
                    raise QuoteStoreError("Give a reason for amending it.")
                stamped = self._store_only(self.managed(quote, at=at, actor=actor))
                carried: dict[str, Any] = {}
                done_to = list(asked.work.changes)
                was: dict[str, Any] = {}
                if way == "keep":
                    done_to += asked.work.numbered
                    self._write_changes(connection, quote, version, asked.work, stamped)
                else:
                    assert isinstance(new, PricedRows) and isinstance(amended, PricedOutputs)
                    done_to += [*asked.work.cleared, *check.charges]
                    # A write of it whole leaves none of the prices it had.
                    was = self._whole(connection, reference, option)
                    carried = {
                        "priced_release": amended.release,
                        "charge": kept_charge(worked, self.haute_version),
                    }
                    stamped = {**stamped, "priced_release": amended.release}
                    self._put(connection, quote, version, new.rows, stamped, AMENDED_STAGES)
                self._record(
                    connection,
                    operation,
                    reference,
                    option,
                    version + 1,
                    at,
                    actor,
                    "amended",
                    reason=reason,
                    changes=json.dumps(
                        {
                            "changes": done_to,
                            "kept": check.charges if way == "keep" else [],
                            "fails": check.fails,
                            "problem": check.problem,
                            **was,
                        },
                        ensure_ascii=False,
                    ),
                    **carried,
                )
                return self._open(connection, reference, option)
        except _NotMovedError:
            self._refuse_amendment(reference, option, version)

    def _repriced(
        self,
        connection: Connection,
        quote: AppQuote,
        written: Values,
        priced: PricedOutputs | str,
    ) -> tuple[PricedRows | str, Worked | None]:
        """*quote* holding *written* and *priced*, as a write of it whole would hold it, with what
        that is worked out to charge; or why it has no price."""
        if isinstance(priced, str):
            return priced, None
        rows, worked = self._as_priced(connection, quote, written, priced)
        return PricedRows(rows, self._failed(rows)), worked

    def _write_changes(
        self,
        connection: Connection,
        quote: AppQuote,
        version: int,
        work: Amended,
        stamped: Mapping[str, Any],
    ) -> None:
        """What *work* changes of *quote* written over *version*, its ``quote_details`` *stamped*
        too, and nothing else: :class:`_NotMovedError`, with nothing written, when it has moved
        past *version*, is archived or takes no amendment at its stage."""
        details = self._details
        own = work.writes[QUOTE_DETAILS_NAME].cells
        moved = connection.execute(
            update(details)
            .where(
                *self._is(quote.reference, quote.option),
                details.c.quote_version == version,
                details.c.archived == false(),
                details.c.stage.in_(AMENDED_STAGES),
            )
            .values(
                **(own[0][1] if own else {}),
                **stamped,
                quote_version=details.c.quote_version + 1,
                content_version=details.c.quote_version + 1,
            )
        )
        if moved.rowcount != 1:
            raise _NotMovedError
        for stored in self._schema.tables:
            writes = work.writes.get(stored.form.name)
            if writes is None or stored.form.name == QUOTE_DETAILS_NAME:
                continue
            of_quote = [
                stored.table.c[self._reference] == quote.reference,
                stored.table.c.quote_option == quote.option,
            ]
            write(connection, stored.table, stored.index, of_quote, writes)

    def _amendment(
        self,
        connection: Connection,
        reference: str,
        option: int,
        version: int,
        values: Values,
        actor: str,
        at: datetime,
    ) -> Amendment:
        """The amendment *values* makes by *actor* at *at* of the quote as *connection* reads it:
        refused when it has moved past *version*, when it takes none, as
        :func:`haute._quote_store._amend.amended` refuses one, and when a bound one is left with
        policy dates it cannot have (:meth:`_refuse_redated`)."""
        quote = self._get(connection, reference, option)
        if quote.version != version:
            raise _NotMovedError
        self._refuse_amend(quote)
        rows = self._rows(connection, reference, option)
        kept = self._schema.kept
        work = amended(self._form, quote.label, _renews(quote), rows, values, kept)
        self._refuse_redated(quote, work.changes)
        managed = self.managed(quote, at=at, actor=actor)
        held, dropped = cells(self._form, rows, kept)
        return Amendment(
            quote=quote,
            rows=rows,
            work=work,
            stored=as_written(held, managed, self._form),
            amended=as_written(values, managed, self._form),
            dropped=dropped,
        )

    def _refuse_redated(self, quote: AppQuote, changes: Iterable[Change]) -> None:
        """Refuse *changes* that leave *quote*, once it is bound, with policy dates it could not
        have been bound with (:meth:`_misdated`), or that move them at all once the term after it
        is bound, which begins as this one ends. A final one's are checked as it is bound."""
        moved = {
            change["column"]: change["after"]
            for change in changes
            if change["table"] == QUOTE_DETAILS_NAME and change["column"] in POLICY_DATES
        }
        if quote.stage != "bound" or not moved:
            return
        if quote.next_bound is not None:
            after = identity_label(quote.reference, quote.next_bound)
            raise QuoteLockedError(
                f"{after} is bound for the next term, so the policy dates of {quote.label} stand."
            )
        why = self._misdated(quote, {**quote.details, **moved})
        if why is not None:
            raise QuoteNotReadyError(f"{quote.label} is bound, so it cannot be left {why}.")

    def _refuse_amend(self, quote: AppQuote) -> None:
        """Refuse to amend *quote* unless it is final, beside an option that is bound too, as one
        reopened there is, or is bound, the policy still stands at it and the days the form gives
        an amendment have not passed since: any other change of a policy is an MTA."""
        if quote.archived:
            raise QuoteLockedError(f"{quote.label} is archived: restore it to change it.")
        _refuse_closed(quote)
        if quote.stage in EDITED_STAGES:
            raise QuoteLockedError(f"{quote.label} still takes changes: save it instead.")
        if quote.kind == "cancellation":
            raise QuoteLockedError(
                f"{quote.label} cancels the policy, which takes no other change until that is "
                "undone."
            )
        if quote.stage == "actioned":
            raise QuoteLockedError(
                f"{quote.label} is actioned: make another MTA to change the policy, or undo this "
                "one if it is wrong."
            )
        if quote.stage == "final":
            return
        self._refuse_not_current(quote, f"make an MTA of it rather than amend {quote.label}")
        days, bound = self._form.amend_days, quote.locked_at
        # One bound no one knows when, as SQL can leave it, may have been bound long ago.
        if bound is not None and self._clock() - bound < timedelta(days=days):
            return
        ago = f"more than {days} {'day' if days == 1 else 'days'} ago"
        since = "is bound" if bound is None or days == 0 else f"was bound {ago}"
        raise QuoteLockedError(f"{quote.label} {since}: make an MTA to change it.")

    def _refuse_amendment(self, reference: str, option: int, version: int) -> NoReturn:
        """Raise why the quote took no amendment over *version*, once nothing was written."""
        self._refuse_change(reference, option, version, "amended")
        raise StaleQuoteError(
            f"{identity_label(reference, option)} has changed since you opened it: open it again "
            "to amend it."
        )

    def _refuse_bind(self, connection: Connection, quote: AppQuote) -> None:
        """Refuse to bind *quote*, final and its reference held, with the one it was renewed
        from, when another option of its term is bound or none of the term before is, when what it
        was renewed from was undone since, when it has not both policy dates, covering a day at
        least and the first on no day the term before covers, or when it holds no amounts from its
        last save: every refund of the policy is worked out from them. A save that passes its
        checks always leaves them, so only a quote an earlier Haute saved last, or SQL brought in,
        is without."""
        if quote.bound_option is not None:
            bound = identity_label(quote.reference, quote.bound_option)
            raise QuoteLockedError(f"{bound} is bound already: a term has one bound quote.")
        self._refuse_undone(connection, quote)
        if quote.term > 1 and quote.earliest_inception is None:
            raise QuoteLockedError(
                f"{quote.label} is in term {quote.term} of {quote.reference}: bind an option of "
                f"term {quote.term - 1} first."
            )
        why = self._misdated(quote, quote.details)
        if why is not None:
            raise QuoteNotReadyError(f"{quote.label} cannot be bound {why}: amend it.")
        amounts = self._schema.by_name(TRANSACTION_NAME).table
        charged = connection.execute(
            select(amounts.c[TOTAL_CHARGED]).where(
                amounts.c[self._reference] == quote.reference,
                amounts.c.quote_option == quote.option,
            )
        ).scalar()
        of_last_save = self._charge_of_last_save(connection, quote.reference, quote.option)
        if charged is None or of_last_save is None:
            raise QuoteNotReadyError(
                f"{quote.label} holds no amounts from its last save: reopen it, then save it and "
                "mark it final again."
            )

    def _misdated(self, quote: AppQuote, details: Mapping[str, Any]) -> str | None:
        """What is wrong with a bound *quote*'s policy dates as *details* give them, in the words
        that say what it is ``with``; None where it has both, covering a day at least, and the
        first is on no day the term before it covers."""
        labels = {
            column.name: column_label(column)
            for table in self._form.data_schema.tables
            if table.name == QUOTE_DETAILS_NAME
            for column in table.columns
        }
        first, last = (labels[name] for name in POLICY_DATES)
        inception, expiry = (details.get(name) for name in POLICY_DATES)
        missing = [labels[name] for name in POLICY_DATES if details.get(name) is None]
        if missing:
            return f"without a value in {' and '.join(missing)}"
        # ISO dates, which sort as the days they are.
        if str(inception) > self._form.last_day(date.fromisoformat(str(expiry))).isoformat():
            said = "after" if str(inception) > str(expiry) else "on"
            return f"with its {first} {said} its {last}"
        earliest = quote.earliest_inception
        if earliest is not None and str(inception) < earliest:
            return (
                f"with its {first} before {day_text(earliest)}, the first day the term before it "
                "does not cover"
            )
        return None

    def _refuse_undo(self, connection: Connection, quote: AppQuote) -> None:
        """Refuse to undo *quote*, its reference held, while a quote not archived rests on it: an
        MTA or a cancellation made of it, any option of the next term, or any of a reference it was
        renewed to (:meth:`_renewed_to`). So only the current version of a term is
        undone."""
        details = self._details
        reference = details.c[self._reference]
        change = connection.execute(
            select(details.c.quote_option, details.c.stage, details.c.source_relation)
            .where(
                reference == quote.reference,
                details.c.source_option == quote.option,
                details.c.source_relation.in_(tuple(CHANGE_NAMES)),
                details.c.archived == false(),
            )
            .order_by(details.c.quote_option)
            .limit(1)
        ).one_or_none()
        if change is not None:
            label = identity_label(quote.reference, int(change.quote_option))
            way = "undo" if change.stage == "actioned" else "archive"
            raise QuoteLockedError(
                f"{label} is {CHANGE_NAMES[change.source_relation]} of {quote.label}: {way} "
                f"{label} before undoing {quote.label}."
            )
        later = connection.execute(
            select(details.c.quote_option, details.c.stage)
            .where(
                reference == quote.reference,
                details.c.term == quote.term + 1,
                details.c.archived == false(),
            )
            .order_by(details.c.quote_option)
            .limit(1)
        ).one_or_none()
        if later is not None:
            # Whichever version of this term it was renewed from.
            label = identity_label(quote.reference, int(later.quote_option))
            raise _resting(quote, f"{label} is of the next term", label, later.stage)
        for _, used in self._renewed_to(connection, quote.reference, quote.option):
            label = identity_label(used[0], int(used.quote_option))
            raise _resting(quote, f"{quote.label} was renewed to {label}", label, used.stage)

    def finalise(
        self, reference: str, option: int, *, version: int, actor: str, release: str
    ) -> AppQuote:
        """Mark the quote final: it must be a draft priced on *release*, the release running,
        passing every check of its form (``haute._workbench_checks.quote_checks``)."""

        def refuse(connection: Connection, quote: AppQuote) -> None:
            self._refuse_unready(connection, quote, release, "marking", "marked final", " final")

        return self._change(
            reference,
            option,
            version,
            actor,
            "finalised",
            {"stage": "final"},
            archived=False,
            stages=("draft",),
            refuse=refuse,
        )

    def _refuse_unready(
        self,
        connection: Connection,
        quote: AppQuote,
        release: str,
        doing: str,
        done: str,
        to: str = "",
    ) -> None:
        """Refuse what a quote is only ready for priced on *release*, the release running, unless
        it is a cancellation, which nothing prices, and passing every check of its form, among
        them that what it charges is known: *doing* it *to* something, which it is *done* by."""
        if quote.kind != "cancellation" and quote.priced_release != release:
            # Said as the underwriter knows it, by its saves: never priced or unpriced.
            raise QuoteNotReadyError(
                f"Save {quote.label} without errors before {doing} it{to}."
                if quote.priced_release is None
                else f"{quote.label} was saved on release {quote.priced_release}, not this one, "
                f"{release}: save it again before {doing} it{to}."
            )
        rows = self._rows(connection, quote.reference, quote.option)
        failing = [check_text(self._form, check) for check in self._failed(rows)]
        if failing:
            raise QuoteNotReadyError(
                f"{quote.label} cannot be {done} yet: " + "; ".join(failing) + ".",
                failing=failing,
            )

    def _set_validation(self, connection: Connection, reference: str, option: int) -> None:
        """Set the quote's ``validation_passed`` from its rows as *connection* has just written
        them: whether they pass every check marking it final or actioning it makes
        (:meth:`_failed`), read back as those read them, so the two never differ. Only a write of
        the quote's rows changes what it says."""
        passed = not self._failed(self._rows(connection, reference, option))
        connection.execute(
            update(self._details)
            .where(*self._is(reference, option))
            .values(validation_passed=passed)
        )

    def _failed(self, rows: Mapping[str, Rows]) -> list[Check]:
        """Each check the quote's stored *rows* fail, in the checks' order, a row of a numbered
        table named by its number on the sheet; the rules of an input the sheets hide for the
        quote's values are not checked."""
        values, _ = cells(self._form, rows, self._schema.kept)
        shown = visibility(self._form, values)
        held = sheet_numbered(self._form, rows)
        checks = quote_checks(self._form, held, shown.hidden, shown.left_out)
        return [check for check in checks if not check.passed]

    def read_to_export(self, reference: str, option: int, *, release: str) -> OpenQuote:
        """The quote with what it holds, read to be exported: refused when it takes no Export as
        it stands (:meth:`_refuse_export`)."""
        opened = self.read(reference, option)
        with self._engine.connect() as connection:
            self._refuse_export(connection, opened.quote, release)
        return opened

    def _refuse_export(self, connection: Connection, quote: AppQuote, release: str) -> None:
        """Refuse to export a draft, a declined quote, which may never have been final, and an MTA
        or a cancellation at quote that could not be actioned as it stands: it has no stage before
        that one to be sent out from."""
        if quote.stage == "draft":
            raise QuoteNotReadyError(f"Mark {quote.label} final before exporting it.")
        if quote.stage == "declined":
            raise QuoteLockedError(f"{quote.label} is declined, so it is not exported.")
        if quote.stage == "quote":
            if quote.archived:
                raise QuoteLockedError(f"{quote.label} is archived: restore it to export it.")
            _refuse_out_of_date(quote)
            self._refuse_unready(connection, quote, release, "exporting", "exported")

    def record_export(
        self, reference: str, option: int, *, version: int, actor: str, release: str
    ) -> None:
        """Record in the quote's activity that *actor* exported it at *version*, which moves
        no version: refused, nothing recorded, when it has moved past *version* since it was
        read for the export (:class:`StaleQuoteError`) or takes no Export as it stands
        (:meth:`_refuse_export`). A change at quote can be saved again, so its row names the
        version sent out."""
        actor = _check_principal(actor, "Who exports a quote")
        at = self._clock()
        with self._changing(reference, option) as connection:
            quote = self._get(connection, reference, option)
            if quote.version != version:
                raise StaleQuoteError(f"{quote.label} has changed since you opened it.")
            self._refuse_export(connection, quote, release)
            self._record(
                connection,
                _server_key(),
                reference,
                option,
                version,
                at,
                actor,
                "exported",
                priced_release=quote.priced_release,
            )

    def set_note(self, reference: str, option: int, *, actor: str, note: str) -> AppQuote:
        """Put *note*, the handover note, on the quote with who wrote it and when; a blank one
        clears it. A note moves no version: it never conflicts with another write, and one the quote
        holds already as *actor*'s, sent again when its answer was lost, is not written twice."""
        actor = _check_principal(actor, "Who writes a note")
        note = note.strip()
        at = self._clock()
        with self._changing(reference, option) as connection:
            quote = self._get(connection, reference, option)
            if quote.archived:
                raise QuoteLockedError(f"{quote.label} is archived: restore it to change it.")
            by = actor if note else None
            if (quote.note, quote.note_by) == (note, by):
                return quote
            connection.execute(
                update(self._details)
                .where(*self._is(reference, option))
                .values(handover_note=note or None, note_by=by, note_at=at if note else None)
            )
            self._record(
                connection, _server_key(), reference, option, None, at, actor, "noted", note=note
            )
            return self._get(connection, reference, option)

    def _change(
        self,
        reference: str,
        option: int,
        version: int,
        actor: str,
        action: Action,
        changed: Mapping[str, Any],
        *,
        archived: bool,
        stages: Sequence[Stage] = STAGES,
        carried: Mapping[str, Any] | None = None,
        operation: str | None = None,
        refuse: Callable[[Connection, AppQuote], None] | None = None,
        renewal: bool = False,
        keeping: bool = False,
    ) -> AppQuote:
        """One compare-and-swap on the quote's ``quote_details`` row over *version*, where it is
        *archived* and at one of *stages*: its *changed* details set, its administration saying
        who changed it and when, its version moved on, with its activity row, which with *keeping*
        holds every row of the quote's as it was before, whole. What it holds is as
        it was, so its content version stays. One made under *operation*'s key answers what that
        key wrote when it landed. *refuse* says why the quote as it then is, its reference held,
        and with *renewal* the one that was renewed from, does not take the change."""
        actor = _check_principal(actor, "Who changes a quote")
        if operation is not None:
            _check_operation(operation)
        at = self._clock()
        with self._changing(reference, option, renewal=renewal) as connection:
            if operation is not None:
                done = self._replayed(connection, operation, actor, action, reference, option)
                if done is not None:
                    return done
            if refuse is not None:
                quote = self._get(connection, reference, option)
                # One moved on, archived or at another stage is refused by the swap, saying which.
                if (
                    quote.version == version
                    and quote.archived == archived
                    and quote.stage in stages
                ):
                    refuse(connection, quote)
            if keeping:
                kept = json.dumps(self._whole(connection, reference, option), ensure_ascii=False)
                carried = {**(carried or {}), "changes": kept}
            if self._swap(
                connection,
                reference,
                option,
                version,
                at,
                actor,
                action,
                changed,
                archived=archived,
                stages=stages,
                carried=carried,
                operation=operation,
            ):
                return self._get(connection, reference, option)
        self._refuse_change(reference, option, version, action)
        quote = self.get(reference, option)
        if action == "restored":
            raise QuoteLockedError(f"{quote.label} is not archived.")
        if action == "reopened":
            raise QuoteLockedError(f"{quote.label} is not final.")
        if action in CLOSED_STAGES:
            raise QuoteLockedError(
                f"Mark {quote.label} final before marking it not taken up."
                if quote.kind == "quote"
                else f"{quote.label} is {CHANGE_NAMES[quote.kind]}: archive it instead."
            )
        if action in ("finalised", "bound") and quote.kind != "quote":
            raise QuoteLockedError(
                f"{quote.label} is {CHANGE_NAMES[quote.kind]}, which is actioned, never marked "
                "final or bound."
            )
        if action == "finalised":
            raise QuoteLockedError(f"{quote.label} is {quote.stage} already.")
        if action == "bound":
            raise QuoteLockedError(
                f"{quote.label} is bound already."
                if quote.stage == "bound"
                else f"Mark {quote.label} final before binding it."
            )
        if action == "actioned":
            raise QuoteLockedError(
                f"{quote.label} is actioned already."
                if quote.stage == "actioned"
                else f"{quote.label} is no MTA or cancellation, which alone are actioned."
            )
        if action == "undone":
            stands = "bound" if quote.kind == "quote" else "actioned"
            raise QuoteLockedError(f"{quote.label} is not {stands}.")
        raise QuoteLockedError(f"{quote.label} does not take this change as it stands.")

    def _swap(
        self,
        connection: Connection,
        reference: str,
        option: int,
        version: int,
        at: datetime,
        actor: str,
        action: Action,
        changed: Mapping[str, Any],
        *,
        archived: bool,
        stages: Sequence[Stage] = STAGES,
        carried: Mapping[str, Any] | None = None,
        operation: str | None = None,
    ) -> bool:
        """The compare-and-swap of :meth:`_change`, its reference held, with its activity row:
        whether it was made, nothing written when it was not."""
        details = self._details
        moved = connection.execute(
            update(details)
            .where(
                *self._is(reference, option),
                details.c.quote_version == version,
                details.c.archived == archived,
                details.c.stage.in_(stages),
            )
            .values(
                **changed,
                modified_date=at.astimezone(UTC).date(),
                modified_by=actor,
                haute_version=self.haute_version,
                quote_version=details.c.quote_version + 1,
            )
        )
        if moved.rowcount != 1:
            return False
        self._record(
            connection,
            operation or _server_key(),
            reference,
            option,
            version + 1,
            at,
            actor,
            action,
            **dict(carried or {}),
        )
        return True


@dataclass(frozen=True, slots=True)
class _Made:
    """What a new quote is by what it is made from: an option of its own, or an MTA or a
    cancellation; the *source* its row names, with that one's contents; for a change, the entry
    its policy's dates and name are taken from, the *version* it changes or an MTA of the same
    one; made from the version itself the values that *held*, a cancellation's own and what an
    MTA starts from; and for an MTA the inputs of that version, its *policy*, as a request holds
    them. *term* is the one of its reference it is of, and *renews* whether Renew made that."""

    kind: TransactionType
    source: Source | None
    term: int
    renews: bool
    version: AppQuote | None = None
    held: Values | None = None
    policy: Mapping[str, Any] | None = None


def _renews(quote: AppQuote) -> bool:
    """Whether Renew made *quote*'s term, so that whatever is in it is a renewal."""
    return quote.renewed_from is not None


def _taken_since(quote: AppQuote, by: int, so: str) -> QuoteLockedError:
    """Why *quote* is not put back into use under its reference, which the option *by* has taken
    since, and *so* what is not done."""
    label = identity_label(quote.reference, by)
    return QuoteLockedError(f"{quote.reference} is now used by {label}, so {so}.")


def _versions(entries: Iterable[AppQuote]) -> dict[int, int]:
    """The version each of *entries*, of one reference, is at, by its option."""
    return {entry.option: entry.version for entry in entries}


def _resting(quote: AppQuote, why: str, label: str, stage: Stage) -> QuoteLockedError:
    """Why *quote* is not undone while the quote *label*, at *stage*, is in use, and what is done
    of that first: one bound or actioned is undone before it can be archived."""
    way = "undo and archive" if stage in LOCKED_STAGES else "archive"
    return QuoteLockedError(f"{why}: {way} {label} before undoing {quote.label}.")


def _locked_as(entry: AppQuote, steps: Sequence[EntryStep]) -> AppQuote:
    """*entry* with who bound or actioned it and when, which the newest of its *steps* to do so
    says; as it is at any other stage, and where none of them says."""
    done = next((step for step in reversed(steps) if step.action == entry.stage), None)
    if done is None or entry.stage not in LOCKED_STAGES:
        return entry
    return replace(entry, locked_by=done.by, locked_at=done.at)


def _refuse_closed(quote: AppQuote) -> None:
    """Refuse a change of *quote* once it is closed: it is reopened first."""
    for outcome, said in _CLOSED.items():
        if quote.stage == outcome:
            raise QuoteLockedError(
                f"{quote.label} is {said}: reopen it, giving a reason, to change it."
            )


def _refuse_out_of_date(quote: AppQuote) -> None:
    """Refuse what would price *quote*, or carry it on, while it would undo a change made
    since."""
    if quote.out_of_date is not None:
        raise QuoteOutOfDateError(f"{quote.label} is out of date: {quote.out_of_date}.")


def _changes_kept(kept: str | None) -> dict[str, Any]:
    """What an amendment changed, kept and failed, as the history *kept* them; nothing of all
    the quote held (:func:`._held.all_held`), which is for whoever reads the database."""
    held = {} if kept is None else json.loads(kept)
    return {name: held[name] for name in ("changes", "kept", "fails", "problem") if name in held}


class _NotMovedError(Exception):
    """A compare-and-swap updated no row: nothing was written."""


def _replaced(quote: AppQuote, extras: Mapping[str, Any]) -> AppQuote:
    return replace(quote, **extras) if extras else quote
