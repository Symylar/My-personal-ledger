"""Quick add: post an expense or income from one sentence (DESIGN.md §9.7, §10.5).

The parser is pure (ledger.expenses.quickadd). These routes call it, and post
through record_expense or record_income, which use the core's record_entry.
"""

from flask import Blueprint, flash, redirect, request, url_for

from ledger import entries
from ledger.errors import LedgerError
from ledger.expenses.errors import QuickAddError
from ledger.expenses.quickadd import EXPENSE, INCOME, parse_for, record_expense, record_income
from ledger.inr import format_inr, parse_inr_amount
from ledger.money import format_amount
from ledger.web.db import get_conn
from ledger.web.errors import status_for
from ledger.web.routes.dashboard import render_dashboard

bp = Blueprint("quickadd", __name__)

KINDS = (EXPENSE, INCOME)
# The form field holding the other side of the entry, by kind.
MONEY_FIELD = {EXPENSE: "paid_from", INCOME: "received_into"}


def _posted(entry_id: int):
    return redirect(url_for("dashboard.index", posted=entry_id), code=303)


def _record(kind: str, *, amount, category, money_account, entry_date, description, remember_keyword=None) -> int:
    conn = get_conn()
    if kind == INCOME:
        return record_income(conn, amount=amount, income_account_id=category, received_into_account_id=money_account,
                             entry_date=entry_date, description=description, remember_keyword=remember_keyword)
    return record_expense(conn, amount=amount, expense_account_id=category, paid_from_account_id=money_account,
                          entry_date=entry_date, description=description, remember_keyword=remember_keyword)


@bp.post("/quick-add")
def add():
    text = request.form.get("text", "")
    chosen_kind = request.form.get("kind") if request.form.get("kind") in KINDS else None
    conn = get_conn()
    try:
        parsed = parse_for(conn, text)
    except QuickAddError as err:
        return render_dashboard(quick={"text": text, "error": str(err)}, status=400)
    if parsed.is_complete:
        entry_id = _record(
            parsed.kind,
            amount=parsed.amount,
            category=parsed.category_account_id,
            money_account=parsed.money_account_id,
            entry_date=parsed.entry_date,
            description=parsed.description,
        )
        return _posted(entry_id)

    quick = {"text": text, "error": None}
    kind = parsed.kind or chosen_kind
    if kind is None:
        # No keyword matched: first ask whether it's money in or out.
        ask = {"amount_shown": format_inr(parsed.amount), "description": parsed.description}
        return render_dashboard(quick=quick, ask_kind=ask)

    # Something to ask: the category (no keyword matched) and/or the account on the other side.
    money = parsed.received_into_account_id if kind == INCOME else parsed.paid_from_account_id
    category = parsed.category_account_id if parsed.kind == kind else None
    confirm = {
        "kind": kind,
        "amount": format_amount(parsed.amount),
        "amount_shown": format_inr(parsed.amount),
        "date": parsed.entry_date.isoformat(),
        "description": parsed.description,
        "category": "" if category is None else str(category),
        "money": "" if money is None else str(money),
        "keyword": parsed.suggested_keyword,
        "remember": category is None and bool(parsed.suggested_keyword),
        "needs_category": category is None,
        "needs_money": money is None,
        "error": None,
    }
    return render_dashboard(quick=quick, confirm=confirm)


@bp.post("/quick-add/confirm")
def confirm():
    f = request.form
    kind = f.get("kind") if f.get("kind") in KINDS else EXPENSE
    form = {
        "kind": kind,
        "amount": f.get("amount", "").strip(),
        "date": f.get("date", "").strip(),
        "description": f.get("description", "").strip(),
        "category": f.get("category", "").strip(),
        "money": f.get(MONEY_FIELD[kind], "").strip(),
        "keyword": f.get("keyword", "").strip(),
        "remember": f.get("remember") == "1",
        "needs_category": f.get("needs_category") == "1",
        "needs_money": f.get("needs_money") == "1" or f.get("needs_paid_from") == "1",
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
    if not form["money"].isdigit():
        return again("Choose where the money went." if kind == INCOME else "Choose where the money came from.")
    if form["remember"] and not form["keyword"]:
        return again("Type the keyword to remember, or untick “Remember”.")
    try:
        entry_id = _record(
            kind,
            amount=parse_inr_amount(form["amount"]),
            category=int(form["category"]),
            money_account=int(form["money"]),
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
