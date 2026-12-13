"""Reports: the trial balance."""

from flask import Blueprint, render_template, request

from ledger.reports import trial_balance
from ledger.web.db import get_conn

bp = Blueprint("reports", __name__)


@bp.get("/reports/trial-balance")
def trial_balance_page():
    as_of = request.args.get("as_of") or None
    show_all = request.args.get("all") == "1"
    tb = trial_balance(get_conn(), as_of=as_of)  # a bad date raises -> 400 page
    rows = [r for r in tb.rows if show_all or r.debit or r.credit]
    return render_template("trial_balance.html", tb=tb, rows=rows, show_all=show_all)
