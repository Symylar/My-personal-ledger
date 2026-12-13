"""Journal entries: new-entry form, entry detail and its actions."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ledger import entries
from ledger.accounts import ACCOUNT_TYPES, list_accounts
from ledger.db import transaction
from ledger.errors import InvalidEntryError, LedgerError, PostedEntryImmutableError
from ledger.money import format_amount
from ledger.web.db import get_conn
from ledger.web.errors import status_for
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


def render_detail(entry_id: int, status: int = 200, error: str | None = None):
    conn = get_conn()
    entry = entries.get_entry(conn, entry_id)  # 404 via the error handler if missing
    names = {a.id: a.name for a in list_accounts(conn)}
    return (
        render_template(
            "entry_detail.html", entry=entry, names=names, today=entries._today(), error=error
        ),
        status,
    )


@bp.get("/entries/<int:entry_id>")
def detail(entry_id: int):
    return render_detail(entry_id)


@bp.post("/entries/<int:entry_id>/post")
def post(entry_id: int):
    try:
        entries.post_entry(get_conn(), entry_id)
    except LedgerError as err:
        if status_for(err) == 404:
            raise
        return render_detail(entry_id, status=status_for(err), error=f"Couldn't post: {err}")
    flash(f"Posted entry #{entry_id}. It can no longer be changed.", "success")
    return redirect(url_for("entries.detail", entry_id=entry_id), code=303)


@bp.post("/entries/<int:entry_id>/delete")
def delete(entry_id: int):
    try:
        entries.delete_draft(get_conn(), entry_id)
    except LedgerError as err:
        if status_for(err) == 404:
            raise
        return render_detail(entry_id, status=status_for(err), error=str(err))
    flash(f"Deleted draft #{entry_id}.", "success")
    return redirect(url_for("entries.after_delete"), code=303)


@bp.get("/entries/deleted")
def after_delete():
    return redirect(url_for("entries.journal"), code=303)


@bp.get("/entries")
def journal():
    conn = get_conn()
    status = request.args.get("status") or None
    account_text = request.args.get("account") or None
    if account_text is not None and not account_text.isdigit():
        raise InvalidEntryError(f"{account_text!r} is not an account id")
    account_id = int(account_text) if account_text else None
    found = entries.list_entries(conn, status=status, account_id=account_id)  # validates status
    accounts = list_accounts(conn)
    return render_template(
        "journal.html",
        entries=found,
        status=status,
        account_id=account_id,
        account_name=next((a.name for a in accounts if a.id == account_id), None),
        accounts=accounts,
        draft_count=entries.count_drafts(conn),
    )


@bp.post("/entries/<int:entry_id>/reverse")
def reverse(entry_id: int):
    description = request.form.get("description", "").strip() or None
    try:
        new_id = entries.reverse_entry(get_conn(), entry_id, description)
    except LedgerError as err:
        if status_for(err) == 404:
            raise
        return render_detail(entry_id, status=status_for(err), error=f"Couldn't reverse: {err}")
    flash(f"Posted reversal #{new_id} of entry #{entry_id}, dated today.", "success")
    return redirect(url_for("entries.detail", entry_id=new_id), code=303)


def _form_from_entry(entry) -> EntryForm:
    rows = [
        {
            "account_id": str(line.account_id),
            "debit": format_amount(line.debit) if line.debit else "",
            "credit": format_amount(line.credit) if line.credit else "",
        }
        for line in entry.lines
    ]
    return EntryForm(date=entry.entry_date, description=entry.description, rows=rows)


@bp.get("/entries/<int:entry_id>/edit")
def edit(entry_id: int):
    entry = entries.get_entry(get_conn(), entry_id)
    if entry.is_posted:
        return render_detail(
            entry_id, status=409,
            error="Posted entries can't be edited. Reverse it instead, then record the correct entry.",
        )
    return render_form(
        _form_from_entry(entry),
        action_url=url_for("entries.update", entry_id=entry_id),
        title=f"Edit draft #{entry_id}",
    )


@bp.post("/entries/<int:entry_id>/edit")
def update(entry_id: int):
    conn = get_conn()
    entry = entries.get_entry(conn, entry_id)
    if entry.is_posted:
        return render_detail(
            entry_id, status=409,
            error="Posted entries can't be edited. Reverse it instead, then record the correct entry.",
        )
    action = request.form.get("action", "draft")
    form = parse_entry_form(request.form)
    page = dict(action_url=url_for("entries.update", entry_id=entry_id), title=f"Edit draft #{entry_id}")
    if action == "add_line":
        form.errors = {}
        return render_form(form, extra_row=True, **page)
    if not form.ok:
        return render_form(form, status=400, **page)
    try:
        with transaction(conn):  # edit and post together, or neither
            entries.update_draft(conn, entry_id, form.date, form.description, form.lines)
            if action == "post":
                entries.post_entry(conn, entry_id)
    except PostedEntryImmutableError as err:
        return render_detail(entry_id, status=409, error=str(err))
    except LedgerError as err:
        form.errors["form"] = str(err)
        return render_form(form, status=400, **page)
    flash(f"Posted entry #{entry_id}." if action == "post" else f"Saved draft #{entry_id}.", "success")
    return redirect(url_for("entries.detail", entry_id=entry_id), code=303)
