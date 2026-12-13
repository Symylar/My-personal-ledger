"""Summary pages: the monthly summary and the 12-month history, spend and income."""

from flask import Blueprint, render_template, request

from ledger import entries
from ledger.expenses.spending import (
    month_label,
    monthly_summary,
    parse_month,
    shift_month,
    spending_history,
)
from ledger.web.charts import income_spend_chart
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


@bp.get("/spending/history")
def history():
    this_month = _this_month()
    end = parse_month(request.args.get("end") or this_month)
    h = spending_history(get_conn(), end, months=12)
    return render_template(
        "history.html",
        h=h,
        chart=income_spend_chart(h.months, h.income_totals, h.totals),
        labels={m: month_label(m) for m in h.months},
        end=end,
        earlier=shift_month(end, -12),
        later=min(shift_month(end, 12), this_month) if end < this_month else None,
        this_month=this_month,
    )
