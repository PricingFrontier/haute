"""Saved policy decisions shared by the store and the underwriter app."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, get_args

from haute._quote_store._schema import CLOSED_STAGES, Stage
from haute._quote_store._store import QuoteLockedError, QuoteNotReadyError, QuoteOutOfDateError
from haute._workbench_checks import day_text
from haute._workbench_form import (
    CHANGE_NAMES,
    POLICY_DATES,
    QUOTE_DETAILS_CHECKED,
    QUOTE_DETAILS_NAME,
    FormSpec,
    column_label,
)

if TYPE_CHECKING:
    from sqlalchemy import Row

    from haute._quote_store._book import AppQuote


Relation = Literal["duplicate", "renewal", "alternative", "mta", "cancellation"]

STEPS: dict[str, tuple[Stage, ...]] = {
    "final": ("draft",),
    "bind": ("final",),
    "declined": ("draft", "final"),
    "not_taken_up": ("final",),
    "reopen": ("final", *CLOSED_STAGES),
    "action": ("quote",),
    "undo bind": ("bound",),
    "undo action": ("actioned",),
    "archive": ("draft", "final", "quote", *CLOSED_STAGES),
    "amend": ("final", "bound"),
}


def misdated(form: FormSpec, quote: AppQuote, details: Mapping[str, Any]) -> str | None:
    """What is wrong with a bound *quote*'s policy dates as *details* give them, in the words
    that say what it is ``with``; None where it has both, covering a day at least, and the
    first is on no day the term before it covers."""
    labels = {
        column.name: column_label(column)
        for table in form.data_schema.tables
        if table.name == QUOTE_DETAILS_NAME
        for column in table.columns
    }
    first, last = (labels[name] for name in POLICY_DATES)
    inception, expiry = (details.get(name) for name in POLICY_DATES)
    missing = [labels[name] for name in POLICY_DATES if details.get(name) is None]
    if missing:
        return f"without a value in {' and '.join(missing)}"
    # ISO dates, which sort as the days they are.
    if str(inception) > form.last_day(date.fromisoformat(str(expiry))).isoformat():
        said = "after" if str(inception) > str(expiry) else "on"
        return f"with its {first} {said} its {last}"
    earliest = quote.earliest_inception
    if earliest is not None and str(inception) < earliest:
        return (
            f"with its {first} before {day_text(earliest)}, the first day the term before it "
            "does not cover"
        )
    return None


def amend_until(quote: AppQuote, form: FormSpec) -> datetime | None:
    if quote.stage != "bound" or quote.locked_at is None or form.amend_days == 0:
        return None
    return quote.locked_at + timedelta(days=form.amend_days)


def superseded(quote: AppQuote) -> str | None:
    current = quote.current_option
    if current is None or current == quote.option:
        return None
    stage = "bound" if current == quote.bound_option else "actioned"
    return f"{quote.reference}/{current} is {stage}"


def binding_problem(
    quote: AppQuote, form: FormSpec
) -> QuoteLockedError | QuoteNotReadyError | None:
    if quote.bound_option is not None:
        bound = f"{quote.reference}/{quote.bound_option}"
        return QuoteLockedError(f"{bound} is bound already: a term has one bound quote.")
    if quote.term > 1 and quote.earliest_inception is None:
        return QuoteLockedError(
            f"{quote.label} is in term {quote.term} of {quote.reference}: bind an option of "
            f"term {quote.term - 1} first."
        )
    why = misdated(form, quote, quote.details)
    if why is not None:
        return QuoteNotReadyError(f"{quote.label} cannot be bound {why}: amend it.")
    if quote.missing_amounts:
        return QuoteNotReadyError(
            f"{quote.label} holds no amounts from its last save: reopen it, then save it and "
            "mark it final again."
        )

    return None


def source_problems(quote: AppQuote) -> dict[str, str]:
    """Reasons to refuse each way of deriving a new entry from this option."""
    reasons: dict[str, str] = {}
    newer = superseded(quote)
    if quote.kind == "cancellation":
        reasons["duplicate"] = reasons["alternative"] = (
            f"{quote.label} is a cancellation: nothing but a renewal is made from it."
        )
    elif quote.stage == "quote":
        if quote.out_of_date:
            reasons["alternative"] = f"{quote.label} is out of date: {quote.out_of_date}."
    elif quote.bound_option is not None:
        reasons["alternative"] = (
            f"{quote.reference}/{quote.bound_option} is bound, so its term takes no alternative."
        )
    if quote.stage == "quote":
        reasons["renewal"] = (
            f"Out of date: {quote.out_of_date}"
            if quote.out_of_date
            else f"Action {quote.label} before renewing it."
        )
    elif newer:
        reasons["renewal"] = f"{newer}: renew it rather than {quote.label}."
    if quote.next_bound is not None:
        reasons["continue"] = (
            f"{quote.reference}/{quote.next_bound} is bound for the next term: "
            f"renew it rather than {quote.label}."
        )
    for kind, said in CHANGE_NAMES.items():
        if quote.current_option is None:
            reasons[kind] = f"Bind {quote.label} before making {said} of it."
        elif newer:
            reasons[kind] = f"{newer}: make {said} of it rather than of {quote.label}."
        elif quote.kind == "cancellation":
            reasons[kind] = (
                f"{quote.label} cancels the policy, which takes no other change until that is "
                "undone."
            )
    if quote.undone_renewal:
        for name in ("restore", "renewal", "alternative"):
            reasons[name] = quote.undone_renewal
    if quote.missing_source and quote.source is not None:
        reasons["restore"] = (
            f"{quote.label} changes {quote.source.label}, which was undone since: "
            f"it can be restored once {quote.source.label} is the policy again."
        )
    if quote.taken_by is not None:
        used = f"{quote.reference} is now used by {quote.reference}/{quote.taken_by}"
        reasons["restore"] = f"{used}, so {quote.label} stays archived."
        for name in ("alternative", "continue", "mta", "cancellation"):
            reasons[name] = f"{used}, so nothing more is made under it from {quote.label}."
    return reasons


def refuse_source(quote: AppQuote, relation: Relation, continues: bool) -> None:
    reasons = source_problems(quote)
    why = reasons.get("continue") if continues else None
    if why := why or reasons.get(relation):
        if (
            relation == "alternative"
            and quote.kind == "mta"
            and quote.out_of_date
            and not quote.taken_by
        ):
            raise QuoteOutOfDateError(why)
        raise QuoteLockedError(why)


def pricing_problem(quote: AppQuote, release: str, doing: str, to: str = "") -> str | None:
    if quote.kind == "cancellation" or quote.priced_release == release:
        return None
    if quote.priced_release is None:
        return f"Save {quote.label} without errors before {doing} it{to}."
    return (
        f"{quote.label} was saved on release {quote.priced_release}, not this one, "
        f"{release}: save it again before {doing} it{to}."
    )


def blocked_actions(
    quote: AppQuote, form: FormSpec, release: str, now: datetime, *, can_edit: bool = True
) -> dict[str, str]:
    """Reasons for unavailable commands on the saved snapshot. Writes check fresh facts."""
    reasons = _saved_actions(quote, form, release, now)
    # Anyone who can read a quote can export it, even without permission to action it.
    if problem := export_problem(quote):
        reasons["export"] = str(problem)
    elif quote.stage == "quote":
        if "action" in reasons:
            reasons["export"] = reasons["action"]
        elif quote.details.get(QUOTE_DETAILS_CHECKED) is not True:
            reasons["export"] = "Save the change with its checks passed first."
    if not can_edit:
        commands = (*STEPS, *get_args(Relation), "continue", "restore")
        reasons.update(dict.fromkeys(commands, "Changing quotes requires the edit role."))
    return reasons


def export_problem(quote: AppQuote) -> QuoteNotReadyError | QuoteLockedError | None:
    if quote.stage == "draft":
        return QuoteNotReadyError(f"Mark {quote.label} final before exporting it.")
    if quote.stage == "declined":
        return QuoteLockedError(f"{quote.label} is declined, so it is not exported.")
    if quote.stage == "quote" and quote.archived:
        return QuoteLockedError(f"{quote.label} is archived: restore it to export it.")
    return None


def _stage_reason(quote: AppQuote, name: str) -> str:
    """Explain an action already ruled out by STEPS."""
    label, stage, kind = quote.label, quote.stage, quote.kind
    if kind != "quote":
        if name == "amend":
            if stage == "quote":
                if quote.out_of_date:
                    return f"Out of date: {quote.out_of_date}"
                return "Still at quote: edit it instead"
            if kind == "cancellation":
                return "The policy is cancelled"
            return f"{label} is actioned: make another MTA instead"
        if name in ("final", "bind", "undo bind"):
            what = "An MTA" if kind == "mta" else "A cancellation"
            return f"{what} is actioned, not " + ("marked final" if name == "final" else "bound")
        return {
            "declined": "Only a quote is declined",
            "not_taken_up": "Only a quote is marked not taken up",
            "reopen": "Only a quote is reopened",
            "action": f"{label} is already actioned",
            "undo action": f"{label} is not actioned",
            "archive": f"{label} is actioned: undo the action first",
        }[name]

    if name in ("action", "undo action"):
        return "Only an MTA or a cancellation is actioned"
    if name == "undo bind":
        return f"{label} is not bound"
    if stage == "draft":
        if name == "amend":
            return "Still a draft: edit it instead"
        if name == "reopen":
            return f"{label} is already a draft"
        return "Mark it final first"
    if stage == "bound" and name in ("reopen", "archive"):
        return f"{label} is bound: undo the bind first"
    state = stage.replace("_", " ")
    if stage in CLOSED_STAGES and name != stage:
        step = "instead" if name == "amend" else "first"
        return f"{label} is {state}: reopen it {step}"
    return f"{label} is already {state}"


def _saved_actions(quote: AppQuote, form: FormSpec, release: str, now: datetime) -> dict[str, str]:
    reasons = source_problems(quote)
    stage = quote.stage
    for name, stages in STEPS.items():
        if stage not in stages:
            reasons[name] = _stage_reason(quote, name)
        elif quote.archived:
            reasons[name] = "Restore it first"
    if quote.archived:
        return reasons
    if stage in ("draft", "quote"):
        step = "final" if stage == "draft" else "action"
        if quote.out_of_date:
            reasons[step] = f"Out of date: {quote.out_of_date}"
        elif problem := pricing_problem(
            quote,
            release,
            "marking" if step == "final" else "actioning",
            " final" if step == "final" else "",
        ):
            reasons[step] = problem
        elif quote.details.get(QUOTE_DETAILS_CHECKED) is False:
            reasons[step] = "The quote does not pass Validation"
    if stage == "final" and (binding := binding_problem(quote, form)):
        reasons["bind"] = str(binding)
    if stage == "bound":
        until = amend_until(quote, form)
        if newer := superseded(quote):
            reasons["amend"] = newer
        elif until is None or now >= until:
            reasons["amend"] = (
                f"{quote.label} is outside the amendment period. Make an MTA instead."
            )
    if stage in ("bound", "actioned"):
        undo = "undo bind" if stage == "bound" else "undo action"
        if newer := superseded(quote):
            reasons[undo] = newer
        elif quote.undo_problem:
            reasons[undo] = quote.undo_problem
    return reasons


def resting(why: str, label: str, stage: Stage, original: str) -> str:
    way = "undo and archive" if stage in ("bound", "actioned") else "archive"
    return f"{why}: {way} {label} before undoing {original}."


def undo_problems(reference: str, entries: Sequence[Row[Any]]) -> dict[int, str]:
    """First live dependent of each locked entry, from the rows already read for the term."""
    changes: dict[int, Row[Any]] = {}
    terms: dict[int, Row[Any]] = {}
    for row in entries:
        if not row.archived:
            terms.setdefault(int(row.term or 1), row)
            if row.source_relation in CHANGE_NAMES:
                changes.setdefault(int(row.source_option), row)
    problems: dict[int, str] = {}
    for row in entries:
        if row.stage not in ("bound", "actioned"):
            continue
        option = int(row.quote_option)
        original = f"{reference}/{option}"
        if (change := changes.get(option)) is not None:
            label = f"{reference}/{change.quote_option}"
            way = "undo" if change.stage == "actioned" else "archive"
            problems[option] = (
                f"{label} is {CHANGE_NAMES[change.source_relation]} of {original}: "
                f"{way} {label} before undoing {original}."
            )
        elif (later := terms.get(int(row.term or 1) + 1)) is not None:
            label = f"{reference}/{later.quote_option}"
            problems[option] = resting(f"{label} is of the next term", label, later.stage, original)
    return problems
