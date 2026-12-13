"""Journal entries: new-entry form, entry detail (actions arrive in slice 16)."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ledger import entries
from ledger.accounts import ACCOUNT_TYPES, list_accounts
from ledger.errors import LedgerError
from ledger.web.db import get_conn
from ledger.web.forms import EntryForm, blank_row, parse_entry_form, typed_totals

bp = Blueprint("entries", __name__)

MIN_ROWS = 2


def _account_groups(conn):
    accounts = list_accounts(conn)
    return [(t, [a for a in accounts if a.type == t]) for t in ACCOUNT_TYPES]


def render_form(form: EntryForm, *, action_url: str, title: str, status: int = 200, extra_row=False):
    rows = list(form.rows)
    if extra_row:
        rows.append(blank_row())
    while len(rows) < MIN_ROWS:
        rows.append(blank_row())
    form.rows = rows
    debit_total, credit_total = typed_totals(rows)
    return (
        render_template(
            "entry_form.html",
            form=form,
            title=title,
            action_url=action_url,
            account_groups=_account_groups(get_conn()),
            debit_total=debit_total,
            credit_total=credit_total,
        ),
        status,
    )


@bp.get("/entries/new")
def new():
    form = EntryForm(date=entries._today().isoformat())
    return render_form(form, action_url=url_for("entries.create"), title="New journal entry")


@bp.post("/entries")
def create():
    action = request.form.get("action", "draft")
    form = parse_entry_form(request.form)
    page = dict(action_url=url_for("entries.create"), title="New journal entry")
    if action == "add_line":
        form.errors = {}
        return render_form(form, extra_row=True, **page)
    if not form.ok:
        return render_form(form, status=400, **page)
    conn = get_conn()
    try:
        if action == "post":
            entry_id = entries.record_entry(conn, form.date, form.description, form.lines)
            flash(f"Posted entry #{entry_id}.", "success")
        else:
            entry_id = entries.create_draft(conn, form.date, form.description, form.lines)
            flash(f"Saved draft #{entry_id}. It won't count toward balances until it's posted.", "success")
    except LedgerError as err:
        form.errors["form"] = str(err)
        return render_form(form, status=400, **page)
    return redirect(url_for("entries.detail", entry_id=entry_id), code=303)


def render_detail(entry_id: int, status: int = 200):
    conn = get_conn()
    entry = entries.get_entry(conn, entry_id)  # 404 via the error handler if missing
    names = {a.id: a.name for a in list_accounts(conn)}
    return (
        render_template("entry_detail.html", entry=entry, names=names, today=entries._today()),
        status,
    )


@bp.get("/entries/<int:entry_id>")
def detail(entry_id: int):
    return render_detail(entry_id)
