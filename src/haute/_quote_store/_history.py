"""The history of a policy's entries (specs/workbench): each as a row for every step of its life, in
order, the last of them the entry as it stands, with the premium at each and what that differs by.

The rows are read from what was done to an entry, ``haute_activity``, and kept nowhere: the tables
hold it once, as it stands. So a row says no more of an entry as it was than the history does, which
of all it held then is what it charged.

What no row shows, for whoever reads the database, is all an entry held where the history keeps that
too: before a write that leaves none of it (:func:`all_held`).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import (
    Column,
    Connection,
    MetaData,
    Row,
    Select,
    Table,
    func,
    inspect,
    literal_column,
    or_,
    select,
)

from haute._json_safe import to_json_safe
from haute._logging import get_logger
from haute._quote_store._catalogue import CatalogueTable, read_catalogue
from haute._quote_store._providers import VIEW_DEFINITION, hiding, lacking
from haute._quote_store._schema import (
    ACTIVITY_TABLE,
    QUOTE_DETAILS_NAME,
    QUOTE_OPTION,
    Stage,
    StoreSchema,
)
from haute._quote_store._store import QuoteStoreError
from haute._workbench_change import EntryCharge, Worked, notices_of
from haute._workbench_charge import summed
from haute._workbench_transaction import FULL_TERM_PREMIUM, PREMIUM_CHARGED

if TYPE_CHECKING:
    from haute._quote_store._book import AppQuote

logger = get_logger(component="quote_store")

#: What is done to an entry that is a step of its life: the rest, as assigning it, is none.
StepAction = Literal[
    "created",
    "saved",
    "finalised",
    "reopened",
    "bound",
    "actioned",
    "undone",
    "amended",
    "declined",
    "not_taken_up",
]
#: The stage each step leaves an option of its own at, and an MTA or a cancellation; None for
#: one that leaves either where it was.
_LEFT_AT: dict[StepAction, tuple[Stage, Stage] | None] = {
    "created": ("draft", "quote"),
    "saved": ("draft", "quote"),
    "finalised": ("final", "final"),
    "reopened": ("draft", "draft"),
    "bound": ("bound", "bound"),
    "actioned": ("actioned", "actioned"),
    "undone": ("final", "quote"),
    "amended": None,
    "declined": ("declined", "declined"),
    "not_taken_up": ("not_taken_up", "not_taken_up"),
}


@dataclass(frozen=True, slots=True)
class Premium:
    """A policy's premium, without fees: for its full term, which a cancellation has none of, and
    what is charged. Each is None where it is not known."""

    full_term: float | None = None
    charged: float | None = None


@dataclass(frozen=True, slots=True)
class EntryStep:
    """An entry from one step of its life to the next."""

    stage: Stage
    #: What was done to it; None where the history does not say, as of one SQL brought in.
    action: StepAction | None
    #: The entry's version as that left it, its last save's while it took them: which of its steps
    #: held what a change of it was made from.
    version: int
    #: When, and by whom: its last save's, while it took them.
    at: datetime
    by: str
    reason: str | None
    #: What its policy's premium is with it, charged that of the whole term so far.
    premium: Premium
    #: What that differs by: an MTA's and a cancellation's from the version it changes, as it
    #: was when the change was made, so what is charged is what it charges itself, and an option's
    #: from the step before.
    differs: Premium


@dataclass(slots=True)
class _Begun:
    """A step as it is read: the one that began it, and the write that last priced what it
    holds."""

    stage: Stage
    action: StepAction | None
    version: int
    at: datetime
    by: str
    reason: str | None
    saved: Row[Any] | None


def policy_steps(
    connection: Connection,
    activity: Table,
    amounts: Table,
    reference_name: str,
    reference: str,
    entries: Iterable[AppQuote],
) -> dict[int, list[EntryStep]]:
    """The steps of each of *entries*, every one under *reference* in the order they were made, by
    its option: from what *activity* says was done to it and what *amounts*, the store's
    ``transaction_details``, holds that it charges."""
    held = {
        int(row[0]): Premium(row[1], row[2])
        for row in connection.execute(
            select(
                amounts.c[QUOTE_OPTION], amounts.c[FULL_TERM_PREMIUM], amounts.c[PREMIUM_CHARGED]
            ).where(amounts.c[reference_name] == reference)
        )
    }
    done = {
        int(option): list(rows)
        for option, rows in groupby(
            _done(connection, activity, reference_name, reference), key=lambda row: row.quote_option
        )
    }
    steps: dict[int, list[EntryStep]] = {}
    for entry in entries:
        option, changes = entry.option, None
        if entry.kind != "quote":
            # Always made after the version it changes, so read after it.
            source = entry.source
            changes = (
                Premium()
                if source is None
                else _as_of(steps.get(source.option, ()), source.content_version or 0)
            )
        steps[option] = _steps(entry, done.get(option, ()), held.get(option, Premium()), changes)
    return steps


def _as_of(steps: Sequence[EntryStep], version: int) -> Premium:
    """The premium of the entry whose *steps* these are as its *version* had it, not known where
    its history begins after that."""
    return next((step.premium for step in reversed(steps) if step.version <= version), Premium())


def _done(
    connection: Connection, activity: Table, reference_name: str, reference: str
) -> list[Row[Any]]:
    """What was done to each entry under *reference*, an entry at a time, in order: its steps, but
    a save that another follows before anything else, which says nothing of how it stands now."""
    columns = (
        "activity_id",
        QUOTE_OPTION,
        "quote_version",
        "action",
        "actor",
        "occurred_at",
        "reason",
        "charge",
    )
    after = func.lead(activity.c.action).over(
        partition_by=activity.c[QUOTE_OPTION], order_by=activity.c.activity_id
    )
    every = (
        select(*(activity.c[name] for name in columns), after.label("after"))
        .where(activity.c[reference_name] == reference, activity.c.action.in_(tuple(_LEFT_AT)))
        .subquery()
    )
    query = (
        select(every)
        .where(or_(every.c.action != "saved", every.c.after.is_(None), every.c.after != "saved"))
        .order_by(every.c[QUOTE_OPTION], every.c.activity_id)
    )
    return list(connection.execute(query))


def _steps(
    entry: AppQuote,
    done: Iterable[Row[Any]],
    holds: Premium,
    changes: Premium | None,
) -> list[EntryStep]:
    """The steps of *entry* from what was *done* to it, *holds* what its tables hold that it
    charges, and *changes* what the version it changes had it at, None for an option of its own.
    One at another stage than its history leaves it at, or with none, has a last step of its own as
    it stands."""
    begun: list[_Begun] = []
    saved: Row[Any] | None = None
    stage = entry.stage
    for row in done:
        # An amendment that gave the quote a new price says what that charges, as a save does;
        # one that kept the price it had says nothing.
        if row.action in ("created", "saved") or row.charge is not None:
            saved = row
        if row.action == "saved" and begun:
            last = begun[-1]
            last.version, last.saved = row.quote_version, saved
            last.at, last.by = row.occurred_at, row.actor
            continue
        left = _LEFT_AT[row.action]
        stage = stage if left is None else left[changes is not None]
        begun.append(
            _Begun(
                stage,
                row.action,
                row.quote_version,
                row.occurred_at,
                row.actor,
                row.reason,
                saved,
            )
        )
    if not begun or begun[-1].stage != entry.stage:
        begun.append(
            _Begun(
                entry.stage,
                None,
                entry.content_version,
                entry.saved_at,
                entry.saved_by,
                None,
                saved,
            )
        )
    steps: list[EntryStep] = []
    before = changes or Premium()
    for each in begun:
        own = holds if each.saved is saved else _worked_out(each.saved, entry.label)
        full_term = _less(own.full_term, before.full_term)
        if changes is None:
            premium, differs = own, Premium(full_term, _less(own.charged, before.charged))
            before = own
        else:
            premium = Premium(own.full_term, _more(changes.charged, own.charged))
            differs = Premium(full_term, own.charged)
        steps.append(
            EntryStep(
                stage=each.stage,
                action=each.action,
                version=each.version,
                at=each.at,
                by=each.by,
                reason=each.reason,
                premium=premium,
                differs=differs,
            )
        )
    return steps


def _worked_out(saved: Row[Any] | None, quote: str) -> Premium:
    """The premium the save *saved* of *quote*, its label, worked out."""
    charge = None if saved is None else read_charge(saved.charge, quote)
    if charge is None:
        return Premium()
    return Premium(charge.premium.after, charge.premium.charged)


def _more(amount: float | None, by: float | None) -> float | None:
    return None if amount is None or by is None else summed((amount, by))


def _less(amount: float | None, by: float | None) -> float | None:
    return None if amount is None or by is None else summed((amount, -by))


def kept_charge(worked: Worked | None, haute_version: str | None) -> str | None:
    """What was *worked* out as the history keeps it, beside the Haute that did the sums: a quote's
    own ``haute_version`` is that of its latest change, and nothing prices a cancellation."""
    if worked is None:
        return None
    return json.dumps(
        {"haute_version": haute_version, **worked.answer.model_dump(mode="json")},
        ensure_ascii=False,
    )


def all_held(
    connection: Connection,
    schema: StoreSchema,
    reference: str,
    option: int,
    known: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    """All the quote *reference*/*option* holds as the history keeps it, by table, each day and
    time its ISO text: its rows of the form's tables, *known* as the store reads them, with every
    other column the database holds beside, an output the form has dropped since being one, which
    the next save clears; and its rows of every other table that keeps quotes
    (:func:`_dropped`), which a release whose form has the table still writes over. Refused where
    one of those may not be read: the write it is kept before would leave what the quote holds
    there kept nowhere."""
    quote = (reference, option)
    held: dict[str, list[dict[str, Any]]] = {}
    for stored in schema.tables:
        order = [] if stored.index is None else [stored.index]
        every = _whole_rows(connection, stored.table, schema.identity, quote, order)
        held[stored.form.name] = [
            {**row, **typed} for row, typed in zip(every, known[stored.form.name], strict=True)
        ]
    for found, identity in _dropped(connection, schema):
        named = dict.fromkeys((*identity, *found.primary_key))
        columns: list[Column[Any]] = [Column(name) for name in named]
        table = Table(found.name, MetaData(schema=schema.metadata.schema), *columns)
        rows = _whole_rows(connection, table, identity, quote, found.primary_key)
        if rows:
            held[found.name] = rows
    return {"held": to_json_safe(held)}


def _whole_rows(
    connection: Connection,
    table: Table,
    identity: tuple[str, str],
    quote: tuple[str, int],
    order: Iterable[str],
) -> list[dict[str, Any]]:
    """Every column of each row *table* holds of *quote*, by the two columns *identity* names, in
    the *order* of its columns named."""
    query: Select[Any] = (
        select(literal_column("*"))
        .select_from(table)
        .where(*(table.c[name] == part for name, part in zip(identity, quote, strict=True)))
        .order_by(*(table.c[name] for name in order))
    )
    return [dict(row) for row in connection.execute(query).mappings()]


def _dropped(
    connection: Connection, schema: StoreSchema
) -> list[tuple[CatalogueTable, tuple[str, str]]]:
    """Each table of the database that keeps quotes and is none of *schema*'s, as one the form has
    dropped since is, with what it calls a quote's reference and option, refused where the app's
    sign-in may not read one, or may not be shown every one there is."""
    sql_schema = schema.metadata.schema
    if (hidden_in := hiding(connection, sql_schema)) is not None:
        raise _not_kept(f"see every table of the schema {hidden_in}", VIEW_DEFINITION)
    ours = {ACTIVITY_TABLE, *(stored.table.name for stored in schema.tables)}
    present = inspect(connection).get_table_names(schema=sql_schema)
    others = [name for name in present if name not in ours]
    if not others:
        return []
    catalogue = read_catalogue(connection, sql_schema, [QUOTE_DETAILS_NAME, *others])
    identity = catalogue.identity()
    keeping = [
        (found, names)
        for found in catalogue.tables
        if found.name in others and (names := identity.of(found)) is not None
    ]
    unread = lacking(connection, sql_schema, [(found.name, "SELECT") for found, _ in keeping])
    if unread:
        named = ", ".join(name for name, _ in unread)
        raise _not_kept(f"read {named}, which the form no longer has", "SELECT")
    return keeping


def _not_kept(what: str, grant: str) -> QuoteStoreError:
    """The refusal of a write whose row of the history would leave out something the quote holds:
    *what* the app's sign-in may not do, and what to *grant* it for that."""
    return QuoteStoreError(
        "Not done, as the history could not keep all the quote holds: the app's sign-in may not "
        f"{what}. Ask the database's owners to grant it {grant} there."
    )


class KeptPremium(BaseModel):
    """What the store goes by of a :class:`haute._workbench_change.DatedPremium`."""

    model_config = ConfigDict(extra="ignore")

    option: int | None
    charged: float
    before: float | None = None
    after: float | None = None


class _KeptByDate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    by_date: list[KeptPremium]


def read_by_date(kept: str | None, quote: str) -> list[KeptPremium] | None:
    """The premium of the term with the MTA *quote*, its label, made
    (:attr:`haute._workbench_change.EntryCharge.by_date`), of what the history *kept* of what a
    save of it charged; None, logged, where that does not say. It is read by itself, so whatever
    else a release adds to a charge or drops from it, what is refunded is still known."""
    try:
        return _KeptByDate.model_validate_json(kept or "").by_date
    except ValidationError as exc:
        logger.warning("quote_charge_unreadable", quote=quote, problems=exc.error_count())
        return None


def read_charge(kept: str | None, quote: str) -> EntryCharge | None:
    """What the history *kept* of what a save of *quote*, its label, charged (:func:`kept_charge`).
    The history outlives the release that wrote it: what this one does not know of it is passed
    over, its notices are what this one says of its amounts, and text it cannot read, which none
    should meet, is logged and is None, as nothing kept is."""
    if kept is None:
        return None
    try:
        charge = EntryCharge.model_validate_json(kept, extra="ignore")
    except ValidationError as exc:
        logger.warning("quote_charge_unreadable", quote=quote, problems=exc.error_count())
        return None
    charge.notices = notices_of(charge)
    return charge
