"""The Quotes page's list (specs/workbench): each reference once, by the entry that leads it, with
its status, what is in progress under it and when any of its entries was last saved.

All of it is worked out in the database from ``quote_details`` alone, since nothing writes a row on
the day a renewal begins or a cancellation takes effect. Each statement reads the table once and
joins it to nothing: a SQL Server whose reads lock would otherwise hold one entry's row while it
waited for another's, and a write of the reference wait the other way round. So a page is two, the
first choosing its references with its counts, and holds only while the second finds them as it did.
On such a server a reading of many entries is of one moment only while nothing writes the table
as it is made, and holds those it has read as it waits for the next. So each of the two asks for the
whole table (:data:`_ONE_MOMENT`), holding nothing as it waits.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal, get_args

from sqlalchemy import (
    ColumnElement,
    Connection,
    Dialect,
    Row,
    Subquery,
    Table,
    and_,
    case,
    false,
    func,
    literal,
    or_,
    select,
    true,
)

from haute._quote_store._schema import CLOSED_STAGES, LOCKED_STAGES, Stage
from haute._quote_store._store import QuoteStoreError
from haute._workbench_form import TransactionType

#: What a reference stands at, by its leading entry on the day asked about.
PolicyStatus = Literal["draft", "final", "bound", "cancelled", "declined", "not_taken_up"]
POLICY_STATUSES: tuple[PolicyStatus, ...] = get_args(PolicyStatus)
#: What the list is filtered by: a reference's status, or that every entry of it is archived,
#: whatever its status. Each reference is at one of them.
PolicyFilter = Literal[PolicyStatus, "archived"]
POLICY_FILTERS: tuple[PolicyFilter, ...] = get_args(PolicyFilter)
#: The orders the list is read in, each by one value for the reference.
PolicySort = Literal["saved", "reference", "insured"]

#: A word of a search naming a reference and an option, as an entry is shown: ``ABC-1/2``.
_REFERENCE_OPTION = re.compile(r"(.+)/(\d+)")
_SEARCHED = ("quote_name", "insured", "broker")
#: Asks a SQL Server whose reads lock for the whole table while a statement reads it, so that
#: nothing writes to the rows it has read before it reads the rest, nor waits for one of them. One
#: that reads by snapshots, as every other database here does, reads one moment already and takes
#: no lock for this.
_ONE_MOMENT = "WITH (TABLOCK)"
#: What a SQL Server compares a search's texts under, whatever the case. The collation most of its
#: databases have knows none of the letters of some alphabets and passes over each, so that a
#: search for a word of one would find every quote.
_SEARCH_COLLATION = "Latin1_General_100_CI_AS"
#: What a ``LIKE`` pattern reads as more than itself.
_WILDCARDS = re.compile(r"[\\%_[]")


@dataclass(frozen=True, slots=True)
class PolicyEntry:
    """An entry in progress, as the list names it."""

    option: int
    term: int
    kind: TransactionType
    #: Which of its term's entries of its kind it is, from 1.
    number: int
    stage: Stage
    assignee: str


@dataclass(frozen=True, slots=True)
class PolicyRow:
    """A reference as the list shows it, by its leading entry."""

    reference: str
    title: str
    insured: str | None
    broker: str | None
    inception_date: date | None
    #: The term it stands in, its leading entry's.
    term: int
    status: PolicyStatus
    #: The day its cancellation takes effect on, come or to come; None while none is actioned.
    cancelled_from: date | None
    #: That cancellation is from inception: its term was never in force, come or to come.
    cancelled_from_inception: bool
    #: The day its next term, bound and not cancelled from inception, begins; None while there
    #: is none.
    renews_on: date | None
    #: Every entry is archived.
    archived: bool
    in_progress: list[PolicyEntry]
    saved_at: datetime


@dataclass(frozen=True, slots=True)
class PolicyPage:
    """A page of the list, the cursor of the next when there is one, and how many references are at
    each filter, of those searched for, and ``mine``, with an entry in progress the actor has."""

    policies: list[PolicyRow]
    next_cursor: str | None
    counts: dict[str, int]


@dataclass(frozen=True, slots=True)
class Standing:
    """Where an entry stands among those of its reference, as of its *version*."""

    version: int
    #: Which of its term's entries of its kind it is, from 1.
    number: int
    leads: bool


def term_of(details: Table) -> ColumnElement[int]:
    """The term each row of *details* is of: 1 for one written before the column."""
    return func.coalesce(details.c.term, 1)


def _entries(
    details: Table, reference: str, today: date, *of: ColumnElement[bool], hint: str = ""
) -> Subquery:
    """The entries of *details* that *of* picks, each with the rules of the Quotes page worked out
    for it on *today*: ``number``, which of its term's entries of its kind it is; ``place``, 1 for
    the one that leads its reference; ``open``, 1 while someone may still act on it; and
    ``status``, what it makes a reference it leads. *of* picks references whole. *hint* is what SQL
    Server is told of how to read them."""
    held = details.c
    changes = held.stage.in_(("quote", "actioned"))
    bound = held.stage == "bound"
    locked = held.stage.in_(LOCKED_STAGES)
    of_term: dict[str, Any] = {"partition_by": (held[reference], term_of(details))}
    first = (
        select(
            held[reference].label("reference"),
            held.quote_option.label("option"),
            term_of(details).label("term"),
            case((changes, held.source_relation), else_="new").label("kind"),
            held.stage,
            held.archived,
            held.assignee,
            held.saved_at,
            held.quote_version.label("version"),
            *(held[name] for name in _SEARCHED),
            held.inception_date,
            held.change_date.label("effective_date"),
            case((held.change_from_inception == true(), 1), else_=0).label("from_inception"),
            held.source_option,
            func.coalesce(held.content_version, 0).label("contents"),
            func.coalesce(held.source_version, 0).label("source_contents"),
            func.max(case((bound, held.quote_option))).over(**of_term).label("bound_option"),
            func.max(case((locked, held.quote_option))).over(**of_term).label("current_option"),
            func.max(case((bound, held.inception_date))).over(**of_term).label("begins"),
        )
        .where(*of)
        .with_hint(details, hint, "mssql")
        .subquery("each_entry")
    )
    one = first.c
    current = one.option == one.current_option
    begun = and_(current, one.begins <= today)
    second = select(
        *one,
        func.max(case((current, one.contents)))
        .over(partition_by=(one.reference, one.term))
        .label("current_contents"),
        func.row_number()
        .over(partition_by=(one.reference, one.term, one.kind), order_by=one.option)
        .label("number"),
        func.row_number()
        .over(
            partition_by=one.reference,
            order_by=(
                # The current version of the newest term begun, else of the first; while none is
                # bound, the option saved last, one not archived before any that is, and of those
                # one still open before any declined or not taken up.
                case((begun, 0), (current, 1), else_=2),
                case((begun, -one.term), (current, one.term), else_=0),
                case((one.kind == "new", 0), else_=1),
                case((one.archived == true(), 1), else_=0),
                case((one.stage.in_(CLOSED_STAGES), 1), else_=0),
                one.saved_at.desc(),
                one.option.desc(),
            ),
        )
        .label("place"),
    ).subquery("each_standing")
    two = second.c
    acted_on = and_(
        two.archived == false(),
        or_(
            and_(two.stage.in_(("draft", "final")), two.bound_option.is_(None)),
            # In date: made of the current version, as that still is.
            and_(
                two.stage == "quote",
                two.source_option == two.current_option,
                two.source_contents == two.current_contents,
            ),
        ),
    )
    cancelled = and_(
        two.stage == "actioned",
        two.kind == "cancellation",
        # From inception it was never in force, whether or not that day has come.
        or_(two.effective_date <= today, two.from_inception == 1),
    )
    return select(
        *two,
        case((acted_on, 1), else_=0).label("open"),
        case(
            (two.stage.in_(("draft", "final", *CLOSED_STAGES)), two.stage),
            (cancelled, "cancelled"),
            else_="bound",
        ).label("status"),
    ).subquery("each_rule")


def policy_standings(
    connection: Connection, details: Table, reference: str, of: str, today: date
) -> tuple[PolicyRow, dict[int, Standing]] | None:
    """The reference *of* as the list shows it on *today*, and where each entry under it stands, by
    its option; None when there is none."""
    entries = _entries(details, reference, today, details.c[reference] == of)
    rows = connection.execute(select(entries).order_by(entries.c.option)).all()
    if not rows:
        return None
    return _policy_row(rows), {
        int(row.option): Standing(int(row.version), int(row.number), row.place == 1) for row in rows
    }


def policy_page(
    connection: Connection,
    details: Table,
    reference: str,
    today: date,
    *,
    actor: str,
    statuses: Collection[PolicyFilter],
    search: str,
    assignee: str | None,
    sort: PolicySort,
    cursor: str | None,
    limit: int,
) -> PolicyPage | None:
    """A page of the list for *actor* (:meth:`haute._quote_store.QuoteBook.policies`), its counts
    and its cursor of the moment its references were chosen; None when an entry of one was changed
    or made before its row was read."""
    entries = _entries(details, reference, today, hint=_ONE_MOMENT).c
    leads = entries.place == 1
    words = [_matches(entries, word, connection.dialect) for word in search.split()]

    def any_of(*which: ColumnElement[bool]) -> ColumnElement[int]:
        return func.max(case((and_(*which), 1), else_=0))

    policies = (
        select(
            entries.reference,
            func.max(entries.saved_at).label("saved_at"),
            func.max(case((leads, func.lower(func.coalesce(entries.insured, ""))))).label(
                "insured"
            ),
            case(
                (any_of(entries.archived == false()) == 0, "archived"),
                else_=func.max(case((leads, entries.status))),
            ).label("status"),
            any_of(entries.open == 1, entries.assignee == actor).label("mine"),
            any_of(entries.open == 1, entries.assignee == (assignee or "")).label("theirs"),
            any_of(true(), *words).label("found"),
            # Every change of an entry moves its version on, and one made adds its own.
            func.sum(entries.version).label("versions"),
        )
        .group_by(entries.reference)
        .subquery("each_policy")
        .c
    )
    narrowed = [policies.found == 1]
    if assignee is not None:
        narrowed.append(policies.theirs == 1)
    listed = [*narrowed, policies.status.in_(statuses)]
    if cursor is not None:
        listed.append(_after(policies, sort, cursor))

    def counted(*which: ColumnElement[bool]) -> ColumnElement[int]:
        return func.sum(case((and_(*which), 1), else_=0)).over()

    counts: dict[str, ColumnElement[int]] = {
        "mine": counted(policies.mine == 1),
        **{name: counted(*narrowed, policies.status == name) for name in POLICY_FILTERS},
    }
    key = policies[_SORTED[sort]]
    chosen = select(
        policies.reference,
        key.label("key"),
        policies.versions,
        case((and_(*listed), 1), else_=0).label("listed"),
        *(count.label(f"count_{name}") for name, count in counts.items()),
    ).subquery("each_chosen")
    of = chosen.c
    order = [of.key.desc() if sort == "saved" else of.key.asc()]
    if sort != "reference":
        order.append(of.reference.asc())
    # Those listed come first, so the first row holds the counts though the page has none.
    rows = connection.execute(
        select(chosen).order_by(of.listed.desc(), *order).limit(limit + 1)
    ).all()
    found = [row for row in rows if row.listed == 1]
    held = _rows(connection, details, reference, [row.reference for row in found[:limit]], today)
    if any(versions != row.versions for row, (_, versions) in zip(found, held, strict=False)):
        return None
    return PolicyPage(
        policies=[policy for policy, _ in held],
        next_cursor=cursor_of(found[limit - 1].key, found[limit - 1].reference)
        if len(found) > limit
        else None,
        counts={name: int(rows[0]._mapping[f"count_{name}"]) if rows else 0 for name in counts},
    )


def _rows(
    connection: Connection, details: Table, reference: str, shown: Sequence[str], today: date
) -> list[tuple[PolicyRow, int]]:
    """The row of each reference *shown*, in their order, from its entries as they are now, and
    what their versions come to."""
    if not shown:
        return []
    picked = details.c[reference].in_(shown)
    entries = _entries(details, reference, today, picked, hint=_ONE_MOMENT)
    found: dict[str, list[Row[Any]]] = {}
    query = select(entries).order_by(entries.c.reference, entries.c.option)
    for row in connection.execute(query):
        found.setdefault(row.reference, []).append(row)
    return [(_policy_row(found[name]), sum(e.version for e in found[name])) for name in shown]


def _policy_row(entries: Sequence[Row[Any]]) -> PolicyRow:
    leading = next(entry for entry in entries if entry.place == 1)
    cancels = leading.kind == "cancellation"
    void = {e.term for e in entries if e.stage == "actioned" and e.from_inception}
    later = [
        e for e in entries if e.stage == "bound" and e.term > leading.term and e.term not in void
    ]
    return PolicyRow(
        reference=leading.reference,
        title=entry_title(leading._mapping, f"{leading.reference}/{leading.option}"),
        insured=leading.insured,
        broker=leading.broker,
        inception_date=leading.inception_date,
        term=int(leading.term),
        status=leading.status,
        cancelled_from=leading.effective_date if cancels else None,
        cancelled_from_inception=cancels and bool(leading.from_inception),
        renews_on=min(later, key=lambda e: e.term).inception_date if later else None,
        archived=bool(leading.archived),
        in_progress=[
            PolicyEntry(int(e.option), int(e.term), e.kind, int(e.number), e.stage, e.assignee)
            for e in entries
            if e.open == 1
        ],
        saved_at=max(entry.saved_at for entry in entries),
    )


def entry_title(details: Mapping[Any, Any], label: str) -> str:
    """What a list shows an entry holding *details* as: its name, else its insured, else its
    *label*."""
    for name in ("quote_name", "insured"):
        value = details.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return label


# ── Searching and paging ─────────────────────────────────────────────────────


def _like(term: str) -> str:
    """A ``LIKE`` pattern for *term* anywhere, its wildcards escaped, SQL Server's ``[`` too."""
    escaped = _WILDCARDS.sub(r"\\\g<0>", term)
    return f"%{escaped}%"


def _matches(entries: Any, word: str, dialect: Dialect) -> ColumnElement[bool]:
    """A search word's match of an entry, whatever the case: its reference; ``ABC-1/2`` that
    option alone; its name, insured or broker. The database puts what is typed in small letters
    as it does what is held, since Python has others for a few capitals (``İ``, a last ``Σ``)."""

    def small(value: Any) -> ColumnElement[str]:
        return func.lower(value.collate(_SEARCH_COLLATION) if dialect.name == "mssql" else value)

    def holds(held: Any, typed: str) -> ColumnElement[bool]:
        return small(held).like(small(literal(_like(typed))), escape="\\")

    named = _REFERENCE_OPTION.fullmatch(word)
    if named is not None:
        return and_(holds(entries.reference, named.group(1)), entries.option == int(named.group(2)))
    return or_(
        holds(entries.reference, word),
        *(holds(func.coalesce(entries[name], ""), word) for name in _SEARCHED),
    )


#: The value of a reference each order is by.
_SORTED: dict[PolicySort, str] = {
    "saved": "saved_at",
    "reference": "reference",
    "insured": "insured",
}


_NOT_GIVEN = "The page asked for is not one this list gave."


def cursor_of(*last: Any) -> str:
    """The cursor of the page after a row, by what orders it, *last*, as the database made it."""
    key = [part.isoformat() if isinstance(part, datetime) else part for part in last]
    return base64.urlsafe_b64encode(json.dumps(key).encode("utf-8")).decode("ascii")


def read_cursor(cursor: str, *kinds: type) -> list[Any]:
    """What orders the row before *cursor*'s page (:func:`cursor_of`), each part of its *kinds*."""
    try:
        parts = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")))
        if not isinstance(parts, list) or len(parts) != len(kinds):
            raise ValueError(cursor)
        read = [
            datetime.fromisoformat(part) if kind is datetime else part
            for part, kind in zip(parts, kinds, strict=True)
        ]
    except (ValueError, TypeError) as exc:
        raise QuoteStoreError(_NOT_GIVEN) from exc
    if not all(type(part) is kind for part, kind in zip(read, kinds, strict=True)):
        raise QuoteStoreError(_NOT_GIVEN)
    return read


def _after(policies: Any, sort: PolicySort, cursor: str) -> ColumnElement[bool]:
    key, reference = read_cursor(cursor, datetime if sort == "saved" else str, str)
    column = policies[_SORTED[sort]]
    past: ColumnElement[bool] = column < key if sort == "saved" else column > key
    return or_(past, and_(column == key, policies.reference > reference))
