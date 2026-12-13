"""Dashboard: quick add, balances by type, drafts, recent entries."""

from flask import Blueprint, render_template, request

from ledger.accounts import list_accounts
from ledger.entries import count_drafts, get_entry, list_entries
from ledger.errors import EntryNotFoundError
from ledger.expenses.settings import paid_from_accounts
from ledger.reports import totals_by_type
from ledger.web.db import get_conn

bp = Blueprint("dashboard", __name__)


def _posted_card(conn, text: str | None):
    """What quick add just posted (?posted=ID), for the confirmation card."""
    if not text or not text.isdigit():
        return None
    try:
        entry = get_entry(conn, int(text))
    except EntryNotFoundError:
        return None
    if not entry.is_posted:
        return None
    names = {a.id: a.name for a in list_accounts(conn)}
    return {
        "entry": entry,
        "categories": ", ".join(dict.fromkeys(names[l.account_id] for l in entry.lines if l.debit)),
        "paid_from": ", ".join(dict.fromkeys(names[l.account_id] for l in entry.lines if l.credit)),
    }


def render_dashboard(quick: dict | None = None, confirm: dict | None = None, status: int = 200):
    """The dashboard, optionally with quick-add state: an error, or a confirm panel."""
    conn = get_conn()
    t = totals_by_type(conn)
    right_side = t["liability"] + t["equity"] + t["income"] - t["expense"]
    return (
        render_template(
            "index.html",
            totals=t,
            difference=t["asset"] - right_side,
            draft_count=count_drafts(conn),
            recent=list_entries(conn, limit=5),
            quick=quick or {"text": "", "error": None},
            confirm=confirm,
            posted=None if confirm else _posted_card(conn, request.args.get("posted")),
            expense_accounts=list_accounts(conn, type="expense") if confirm else [],
            paid_from_choices=paid_from_accounts(conn) if confirm else [],
        ),
        status,
    )


@bp.get("/")
def index():
    return render_dashboard()
