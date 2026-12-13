"""Settings page: the default paid-from account for quick add."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ledger.accounts import get_account
from ledger.errors import LedgerError
from ledger.expenses.settings import get_default_paid_from, paid_from_accounts, set_default_paid_from
from ledger.web.db import get_conn

bp = Blueprint("settings", __name__)


def _render(selected: str | None = None, error: str | None = None, status: int = 200):
    conn = get_conn()
    current = get_default_paid_from(conn)
    if selected is None:
        selected = "" if current is None else str(current)
    return (
        render_template(
            "settings.html",
            accounts=paid_from_accounts(conn),
            selected=selected,
            current_name=None if current is None else get_account(conn, current).name,
            error=error,
        ),
        status,
    )


@bp.get("/settings")
def index():
    return _render()


@bp.post("/settings")
def save():
    text = request.form.get("default_paid_from", "").strip()
    if text and not text.isdigit():
        return _render(text, "Choose an account from the list.", 400)
    try:
        set_default_paid_from(get_conn(), int(text) if text else None)
    except LedgerError as err:
        return _render(text, str(err), 400)
    flash("Settings saved.", "success")
    return redirect(url_for("settings.index"), code=303)
