"""Spending pages: the monthly summary (and, from slice 26, the 12-month history)."""

from flask import Blueprint, render_template, request

from ledger import entries
from ledger.expenses.spending import month_label, monthly_summary, parse_month, shift_month
from ledger.web.db import get_conn

bp = Blueprint("spending", __name__)


def _this_month() -> str:
    return parse_month(entries._today())


@bp.get("/spending")
def summary():
    month = parse_month(request.args.get("month") or _this_month())  # bad month -> 400 page
    s = monthly_summary(get_conn(), month)
    this_month = _this_month()
    return render_template(
        "spending.html",
        s=s,
        label=month_label(month),
        previous_label=month_label(s.previous_month),
        prev_month=shift_month(month, -1),
        next_month=shift_month(month, 1) if month < this_month else None,
        this_month=this_month,
    )
