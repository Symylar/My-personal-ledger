"""Turn library errors into HTTP responses (§6.5).

Routes that show a form catch errors themselves and re-render the form
with the user's values. These handlers are the fallback for everything else.
"""

import logging
import sqlite3

from flask import Flask, render_template
from flask_wtf.csrf import CSRFError

from ledger.expenses.errors import RuleNotFoundError
from ledger.errors import (
    AccountNotFoundError,
    AlreadyReversedError,
    EntryNotFoundError,
    EntryNotPostedError,
    LedgerError,
    PostedEntryImmutableError,
)

log = logging.getLogger(__name__)

NOT_FOUND = (EntryNotFoundError, AccountNotFoundError, RuleNotFoundError)
CONFLICT = (PostedEntryImmutableError, EntryNotPostedError, AlreadyReversedError)


def status_for(err: LedgerError) -> int:
    if isinstance(err, NOT_FOUND):
        return 404
    if isinstance(err, CONFLICT):
        return 409
    return 400


def _page(title: str, message: str, status: int):
    return render_template("error.html", title=title, message=message, status=status), status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(LedgerError)
    def ledger_error(err: LedgerError):
        status = status_for(err)
        title = {404: "Not found", 409: "Not allowed"}.get(status, "Something isn't right")
        return _page(title, str(err), status)

    @app.errorhandler(sqlite3.IntegrityError)
    def integrity_error(err: sqlite3.IntegrityError):
        # The database backstop fired: Python validation should have caught this first.
        log.error("Database rule blocked a change the library allowed: %s", err)
        return _page("Not allowed", f"The ledger refused this change: {err}", 409)

    @app.errorhandler(CSRFError)
    def csrf_error(err: CSRFError):
        return _page(
            "Form expired",
            "This form was missing its security token or it had expired. "
            "Go back, reload the page and try again.",
            400,
        )

    @app.errorhandler(404)
    def not_found(_err):
        return _page("Not found", "There is no page at this address.", 404)

    @app.errorhandler(405)
    def method_not_allowed(_err):
        return _page("Not allowed", "That action isn't available here.", 405)
