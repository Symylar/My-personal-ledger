"""Home page. Slice 12 shows a ledger summary; the full dashboard is slice 17."""

from flask import Blueprint, render_template

from ledger.accounts import list_accounts
from ledger.entries import count_drafts, list_entries
from ledger.web.db import get_conn

bp = Blueprint("dashboard", __name__)


@bp.get("/")
def index():
    conn = get_conn()
    return render_template(
        "index.html",
        account_count=len(list_accounts(conn)),
        entry_count=len(list_entries(conn)),
        draft_count=count_drafts(conn),
    )
