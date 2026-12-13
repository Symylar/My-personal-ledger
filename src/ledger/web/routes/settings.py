"""Settings page: the default paid-from (expenses) and received-into (income) accounts."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ledger.accounts import get_account
from ledger.db import transaction
from ledger.errors import LedgerError
from ledger.expenses.settings import (
    effective_received_into,
    get_default_paid_from,
    get_default_received_into,
    paid_from_accounts,
    received_into_accounts,
    set_default_paid_from,
    set_default_received_into,
)
from ledger.web.db import get_conn

bp = Blueprint("settings", __name__)

# form field -> (getter, setter)
SETTINGS = {
    "default_paid_from": (get_default_paid_from, set_default_paid_from),
    "default_received_into": (get_default_received_into, set_default_received_into),
}


def _render(selected: dict[str, str] | None = None, errors: dict[str, str] | None = None, status: int = 200):
    conn = get_conn()
    current = {key: getter(conn) for key, (getter, _) in SETTINGS.items()}
    shown = {key: "" if value is None else str(value) for key, value in current.items()}
    shown.update(selected or {})
    return (
        render_template(
            "settings.html",
            paid_from_choices=paid_from_accounts(conn),
            received_into_choices=received_into_accounts(conn),
            selected=shown,
            current={key: None if value is None else get_account(conn, value).name for key, value in current.items()},
            errors=errors or {},
            fallback_received_into=None if current["default_received_into"] is not None
            else (lambda i: None if i is None else get_account(conn, i).name)(effective_received_into(conn)),
        ),
        status,
    )


@bp.get("/settings")
def index():
    return _render()


@bp.post("/settings")
def save():
    # A field left out of the form leaves that setting as it is.
    values = {key: request.form[key].strip() for key in SETTINGS if key in request.form}
    errors = {key: "Choose an account from the list." for key, text in values.items() if text and not text.isdigit()}
    if errors:
        return _render(values, errors, 400)
    conn = get_conn()
    key = None
    try:
        with transaction(conn):  # both settings change, or neither
            for key, text in values.items():
                SETTINGS[key][1](conn, int(text) if text else None)
    except LedgerError as err:
        return _render(values, {key: str(err)}, 400)
    flash("Settings saved.", "success")
    return redirect(url_for("settings.index"), code=303)
