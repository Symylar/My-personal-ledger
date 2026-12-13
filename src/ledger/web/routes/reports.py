"""Reports: the trial balance and the balance sheet."""

from flask import Blueprint, render_template, request

from ledger.balance_sheet import balance_sheet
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


@bp.get("/reports/balance-sheet")
def balance_sheet_page():
    as_of = request.args.get("as_of") or None  # default: today
    show_all = request.args.get("all") == "1"
    bs = balance_sheet(get_conn(), as_of=as_of)  # a bad date raises -> 400 page
    sections = [
        (key, title, [b for b in rows if show_all or b.balance], total)
        for key, title, rows, total in (
            ("assets", "Assets", bs.assets, bs.total_assets),
            ("liabilities", "Liabilities", bs.liabilities, bs.total_liabilities),
            ("equity", "Equity", bs.equity, bs.total_equity),
        )
    ]
    return render_template("balance_sheet.html", bs=bs, sections=sections, show_all=show_all)
