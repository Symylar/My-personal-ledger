"""Dashboard: quick add, this month's spend, drafts, recent entries."""

from flask import Blueprint, render_template, request

from ledger.accounts import list_accounts
from ledger import entries
from ledger.entries import count_drafts, get_entry, list_entries
from ledger.errors import EntryNotFoundError
from ledger.expenses.settings import paid_from_accounts, received_into_accounts
from ledger.expenses.spending import month_label, monthly_summary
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
    accounts = {a.id: a for a in list_accounts(conn)}
    names = {i: a.name for i, a in accounts.items()}
    income = any(l.credit and accounts[l.account_id].type == "income" for l in entry.lines)
    return {
        "entry": entry,
        "kind": "income" if income else "expense",
        "categories": ", ".join(dict.fromkeys(names[l.account_id] for l in entry.lines if l.debit)),
        "paid_from": ", ".join(dict.fromkeys(names[l.account_id] for l in entry.lines if l.credit)),
    }


def render_dashboard(
    quick: dict | None = None, confirm: dict | None = None, ask_kind: dict | None = None, status: int = 200
):
    """The dashboard, optionally with quick-add state: an error, the "income or
    expense?" question, or a confirm panel."""
    conn = get_conn()
    month = monthly_summary(conn, entries._today())
    return (
        render_template(
            "index.html",
            month=month,
            month_name=month_label(month.month),
            previous_name=month_label(month.previous_month),
            draft_count=count_drafts(conn),
            recent=list_entries(conn, limit=5),
            quick=quick or {"text": "", "error": None},
            confirm=confirm,
            ask_kind=ask_kind,
            posted=None if confirm or ask_kind else _posted_card(conn, request.args.get("posted")),
            category_choices=list_accounts(conn, type=confirm["kind"]) if confirm else [],
            money_choices=(received_into_accounts(conn) if confirm["kind"] == "income" else paid_from_accounts(conn))
            if confirm else [],
        ),
        status,
    )


@bp.get("/")
def index():
    return render_dashboard()
