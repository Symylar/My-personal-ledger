"""Accounts page: list with balances, and a form to add one."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ledger.accounts import ACCOUNT_TYPES, create_account
from ledger.errors import InvalidAccountError
from ledger.reports import balances_by_account, totals_by_type
from ledger.web.db import get_conn

bp = Blueprint("accounts", __name__)


def _render(form: dict | None = None, error: str | None = None, status: int = 200):
    type_filter = request.args.get("type") or None
    if type_filter is not None and type_filter not in ACCOUNT_TYPES:
        raise InvalidAccountError(f"unknown account type {type_filter!r}")
    conn = get_conn()
    balances = [b for b in balances_by_account(conn) if type_filter is None or b.type == type_filter]
    totals = totals_by_type(conn)
    right_side = totals["liability"] + totals["equity"] + totals["income"] - totals["expense"]
    return (
        render_template(
            "accounts.html",
            balances=balances,
            totals=totals,
            difference=totals["asset"] - right_side,
            types=ACCOUNT_TYPES,
            type_filter=type_filter,
            form=form or {"name": "", "type": ""},
            error=error,
        ),
        status,
    )


@bp.get("/accounts")
def index():
    return _render()


@bp.post("/accounts")
def create():
    name = request.form.get("name", "")
    type_ = request.form.get("type", "")
    try:
        create_account(get_conn(), name, type_)
    except InvalidAccountError as err:
        return _render(form={"name": name, "type": type_}, error=str(err), status=400)
    flash(f"Created account {name.strip()} ({type_}).", "success")
    return redirect(url_for("accounts.index"), code=303)
