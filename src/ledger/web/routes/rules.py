"""Keyword rules page: list, add, delete, and add the starter rules (expense and income)."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ledger.accounts import list_accounts
from ledger.errors import LedgerError
from ledger.expenses.rules import add_rule, delete_rule, list_rules, seed_keyword_rules
from ledger.expenses.starter import seed_tracker_accounts
from ledger.web.db import get_conn

bp = Blueprint("rules", __name__)


def _render(form: dict | None = None, error: str | None = None, status: int = 200):
    conn = get_conn()
    rules = list_rules(conn)
    groups: dict[str, dict[str, list]] = {"expense": {}, "income": {}}
    for rule in rules:
        groups[rule.account_type].setdefault(rule.account_name, []).append(rule)
    return (
        render_template(
            "rules.html",
            groups=groups,
            rule_count=len(rules),
            expense_accounts=list_accounts(conn, type="expense"),
            income_accounts=list_accounts(conn, type="income"),
            form=form or {"keyword": "", "account_id": ""},
            error=error,
        ),
        status,
    )


@bp.get("/rules")
def index():
    return _render()


@bp.post("/rules")
def create():
    keyword = request.form.get("keyword", "")
    account_text = request.form.get("account_id", "").strip()
    form = {"keyword": keyword, "account_id": account_text}
    if not account_text.isdigit():
        return _render(form, "Choose a category.", 400)
    try:
        add_rule(get_conn(), keyword, int(account_text))
    except LedgerError as err:  # bad keyword, duplicate, wrong or unknown account
        return _render(form, str(err), 400)
    flash(f"Added a rule for “{keyword.strip()}”.", "success")
    return redirect(url_for("rules.index"), code=303)


@bp.post("/rules/<int:rule_id>/delete")
def delete(rule_id: int):
    delete_rule(get_conn(), rule_id)  # 404 via the error handler if missing
    flash("Deleted the rule.", "success")
    return redirect(url_for("rules.index"), code=303)


@bp.post("/rules/seed")
def seed():
    conn = get_conn()
    accounts = seed_tracker_accounts(conn)  # so the gift rules have somewhere to point
    if accounts:
        flash(f"Added the starter account{'' if len(accounts) == 1 else 's'} {' and '.join(accounts)}.", "success")
    added = seed_keyword_rules(conn)
    flash(f"Added {added} starter rule{'' if added == 1 else 's'}." if added
          else "All the starter rules are already here.", "success")
    return redirect(url_for("rules.index"), code=303)
