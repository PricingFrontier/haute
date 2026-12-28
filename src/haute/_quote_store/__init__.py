"""The workbench's quote store (specs/workbench): the form's own tables in the user's
database, each quote's current state in them, and Haute's activity beside them.

Imported where a store is used, never on the scorer's import path, so a deployed pipeline
loads no database client.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from haute._quote_store._amend_check import AmendmentAnswer, AmendmentCheck
from haute._quote_store._book import (
    ActivityEntry,
    AppQuote,
    OpenQuote,
    Policy,
    PricedOutputs,
    QuoteActivity,
    QuoteBook,
    QuotePage,
    RelatedQuote,
    Source,
    StoreUse,
    as_written,
    check_reference,
    details_of,
    identity_label,
    with_details,
    without_app_details,
)
from haute._quote_store._environment import StoreLocation, connected_store, resolve_store
from haute._quote_store._history import EntryStep, Premium
from haute._quote_store._migrate import Plan, Step, offline_plan, render_sql
from haute._quote_store._policy_list import (
    PolicyEntry,
    PolicyFilter,
    PolicyPage,
    PolicyRow,
    PolicySort,
    PolicyStatus,
)
from haute._quote_store._providers import SignIn
from haute._quote_store._rows import input_rows, stored_inputs
from haute._quote_store._store import (
    HOST_VARIABLES,
    MisfitCell,
    QuoteLockedError,
    QuoteNotFoundError,
    QuoteNotReadyError,
    QuoteOutOfDateError,
    QuoteStoreChangedError,
    QuoteStoreEnvironmentError,
    QuoteStoreError,
    QuoteStoreMismatchError,
    QuoteStoreUnreachableError,
    QuoteValuesError,
    ReferenceTakenError,
    StaleQuoteError,
    StoreMisfit,
    WriteSupersededError,
    open_engine,
    store_url,
)
from haute._workbench_form import FormSpec


def open_book(
    url: str,
    form: FormSpec,
    *,
    environment: str,
    haute_version: str | None,
    clock: Callable[[], datetime] | None = None,
    sql_schema: str | None = None,
    sign_in: SignIn | None = None,
    named_by: str = HOST_VARIABLES,
) -> QuoteBook:
    """The book of quotes on *environment*'s database at *url*, signed in as *sign_in* says,
    holding *form*'s tables in the SQL schema *sql_schema* as far as its catalogue does, each
    way it does not kept to refuse the uses that need them (:func:`open_engine`, a database
    not reached naming *named_by*), written by an app running Haute *haute_version*."""
    engine, schema, misfits = open_engine(
        url,
        form,
        environment=environment,
        sql_schema=sql_schema,
        sign_in=sign_in,
        named_by=named_by,
    )
    return QuoteBook(
        engine,
        schema,
        form,
        haute_version=haute_version,
        clock=clock,
        misfits=misfits,
        environment=environment,
    )


__all__ = [
    "HOST_VARIABLES",
    "ActivityEntry",
    "AmendmentAnswer",
    "AmendmentCheck",
    "AppQuote",
    "EntryStep",
    "MisfitCell",
    "OpenQuote",
    "Plan",
    "Policy",
    "PolicyEntry",
    "PolicyFilter",
    "PolicyPage",
    "PolicyRow",
    "PolicySort",
    "PolicyStatus",
    "Premium",
    "PricedOutputs",
    "QuoteActivity",
    "QuoteBook",
    "QuoteLockedError",
    "QuoteNotFoundError",
    "QuoteNotReadyError",
    "QuoteOutOfDateError",
    "QuotePage",
    "QuoteStoreEnvironmentError",
    "QuoteStoreError",
    "QuoteStoreChangedError",
    "QuoteStoreMismatchError",
    "QuoteStoreUnreachableError",
    "QuoteValuesError",
    "ReferenceTakenError",
    "RelatedQuote",
    "SignIn",
    "Source",
    "Step",
    "StoreLocation",
    "StoreMisfit",
    "StoreUse",
    "StaleQuoteError",
    "WriteSupersededError",
    "as_written",
    "check_reference",
    "connected_store",
    "details_of",
    "identity_label",
    "input_rows",
    "open_book",
    "offline_plan",
    "open_engine",
    "render_sql",
    "resolve_store",
    "store_url",
    "stored_inputs",
    "with_details",
    "without_app_details",
]
