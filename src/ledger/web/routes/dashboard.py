"""Dashboard: balances by type, the accounting-equation check, drafts, recent entries."""

from flask import Blueprint, render_template

from ledger.entries import count_drafts, list_entries
from ledger.reports import totals_by_type
from ledger.web.db import get_conn

bp = Blueprint("dashboard", __name__)


@bp.get("/")
def index():
    conn = get_conn()
    t = totals_by_type(conn)
    right_side = t["liability"] + t["equity"] + t["income"] - t["expense"]
    return render_template(
        "index.html",
        totals=t,
        difference=t["asset"] - right_side,
        draft_count=count_drafts(conn),
        recent=list_entries(conn, limit=5),
    )
