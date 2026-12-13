"""Quick add: post an expense from one sentence (DESIGN.md §9.7).

The parser is pure (ledger.expenses.quickadd). These routes call it, and
post through record_expense, which uses the core's record_entry.
"""

from flask import Blueprint, flash, redirect, request, url_for

from ledger import entries
from ledger.errors import LedgerError
from ledger.expenses.errors import QuickAddError
from ledger.expenses.quickadd import parse_for, record_expense
from ledger.inr import format_inr, parse_inr_amount
from ledger.money import format_amount
from ledger.web.db import get_conn
from ledger.web.errors import status_for
from ledger.web.routes.dashboard import render_dashboard

bp = Blueprint("quickadd", __name__)


def _posted(entry_id: int):
    return redirect(url_for("dashboard.index", posted=entry_id), code=303)


@bp.post("/quick-add")
def add():
    text = request.form.get("text", "")
    conn = get_conn()
    try:
        parsed = parse_for(conn, text)
    except QuickAddError as err:
        return render_dashboard(quick={"text": text, "error": str(err)}, status=400)
    if parsed.is_complete:
        entry_id = record_expense(
            conn,
            amount=parsed.amount,
            expense_account_id=parsed.expense_account_id,
            paid_from_account_id=parsed.paid_from_account_id,
            entry_date=parsed.entry_date,
            description=parsed.description,
        )
        return _posted(entry_id)
    # Something to ask: the category (no keyword matched) and/or where it was paid from.
    confirm = {
        "amount": format_amount(parsed.amount),
        "amount_shown": format_inr(parsed.amount),
        "date": parsed.entry_date.isoformat(),
        "description": parsed.description,
        "category": "" if parsed.expense_account_id is None else str(parsed.expense_account_id),
        "paid_from": "" if parsed.paid_from_account_id is None else str(parsed.paid_from_account_id),
        "keyword": parsed.suggested_keyword,
        "remember": parsed.needs_category and bool(parsed.suggested_keyword),
        "needs_category": parsed.needs_category,
        "needs_paid_from": parsed.needs_paid_from,
        "error": None,
    }
    return render_dashboard(quick={"text": text, "error": None}, confirm=confirm)


@bp.post("/quick-add/confirm")
def confirm():
    f = request.form
    form = {
        "amount": f.get("amount", "").strip(),
        "date": f.get("date", "").strip(),
        "description": f.get("description", "").strip(),
        "category": f.get("category", "").strip(),
        "paid_from": f.get("paid_from", "").strip(),
        "keyword": f.get("keyword", "").strip(),
        "remember": f.get("remember") == "1",
        "needs_category": f.get("needs_category") == "1",
        "needs_paid_from": f.get("needs_paid_from") == "1",
        "error": None,
    }
    quick = {"text": f.get("text", ""), "error": None}

    def again(message: str):
        form["error"] = message
        try:
            form["amount_shown"] = format_inr(parse_inr_amount(form["amount"]))
        except LedgerError:
            form["amount_shown"] = form["amount"]
        return render_dashboard(quick=quick, confirm=form, status=400)

    if not form["category"].isdigit():
        return again("Choose a category.")
    if not form["paid_from"].isdigit():
        return again("Choose where the money came from.")
    if form["remember"] and not form["keyword"]:
        return again("Type the keyword to remember, or untick “Remember”.")
    try:
        amount = parse_inr_amount(form["amount"])
        entry_id = record_expense(
            get_conn(),
            amount=amount,
            expense_account_id=int(form["category"]),
            paid_from_account_id=int(form["paid_from"]),
            entry_date=form["date"],
            description=form["description"],
            remember_keyword=form["keyword"] if form["remember"] else None,
        )
    except LedgerError as err:
        return again(str(err))
    if form["remember"]:
        flash(f"Saved “{form['keyword']}” as a keyword rule. Next time it's categorised automatically.", "success")
    return _posted(entry_id)


@bp.post("/quick-add/<int:entry_id>/reverse")
def reverse(entry_id: int):
    try:
        new_id = entries.reverse_entry(get_conn(), entry_id)
    except LedgerError as err:
        if status_for(err) == 404:
            raise
        flash(f"Couldn't reverse entry #{entry_id}: {err}", "error")
        return redirect(url_for("dashboard.index"), code=303)
    flash(f"Reversed entry #{entry_id} with entry #{new_id}, dated today.", "success")
    return redirect(url_for("dashboard.index"), code=303)
