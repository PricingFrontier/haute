"""The history of a policy's entries (specs/workbench): each as a row for every step of its life, in
order, the last of them the entry as it stands, with the premium at each and what that differs by.

The rows are read from what was done to an entry, ``haute_activity``, and kept nowhere: the tables
hold it once, as it stands. So a row says no more of an entry as it was than the history does, which
of all it held then is what it charged.

What no row shows, for whoever reads the database, is all an entry held where the history keeps that
too: before a write that leaves none of it (:func:`._held.all_held`).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Connection, Row, Table, func, or_, select

from haute._logging import get_logger
from haute._quote_store._schema import QUOTE_OPTION, Stage
from haute._workbench_change import EntryCharge, Worked, notices_of
from haute._workbench_charge import summed
from haute._workbench_transaction import FULL_TERM_PREMIUM, PREMIUM_CHARGED, TOTAL_CHARGED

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
    #: What is charged differs by: an MTA's and a cancellation's from the version it changes, as it
    #: was when the change was made, so what it charges itself, and an option's from the step
    #: before. None where it is not known.
    differs: float | None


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
) -> tuple[dict[int, list[EntryStep]], set[int]]:
    """The steps of each of *entries*, every one under *reference* in the order they were made, by
    its option: from what *activity* says was done to it and what *amounts*, the store's
    ``transaction_details``, holds that it charges."""
    held: dict[int, Premium] = {}
    charged: set[int] = set()
    for row in connection.execute(
        select(
            amounts.c[QUOTE_OPTION],
            amounts.c[FULL_TERM_PREMIUM],
            amounts.c[PREMIUM_CHARGED],
            amounts.c[TOTAL_CHARGED],
        ).where(amounts.c[reference_name] == reference)
    ):
        held[int(row[0])] = Premium(row[1], row[2])
        if row[3] is not None:
            charged.add(int(row[0]))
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
    # A pre-charges save has no activity charge, even if an older total remains.
    for option, history in done.items():
        last = next(
            (
                row
                for row in reversed(history)
                if row.action in ("created", "saved") or row.charge is not None
            ),
            None,
        )
        if last is None or last.charge is None:
            charged.discard(option)
    return steps, charged.intersection(done)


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
    before: float | None = None
    for each in begun:
        own = holds if each.saved is saved else _worked_out(each.saved, entry.label)
        if changes is None:
            premium, differs = own, _less(own.charged, before)
            before = own.charged
        else:
            premium = Premium(own.full_term, _more(changes.charged, own.charged))
            differs = own.charged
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
