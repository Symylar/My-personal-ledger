import re

import pytest

import ledger.entries
from ledger.db import connect


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    from datetime import date

    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 13))


@pytest.fixture
def ids(db_path):
    conn = connect(str(db_path))
    try:
        return {r["name"]: str(r["id"]) for r in conn.execute("SELECT id, name FROM accounts")}
    finally:
        conn.close()


def count(db_path, where="1=1"):
    conn = connect(str(db_path))
    try:
        return conn.execute(f"SELECT COUNT(*) FROM journal_entries WHERE {where}").fetchone()[0]
    finally:
        conn.close()


def entry_data(ids, rows, action="post", date="2026-12-12", description="Groceries at market"):
    data = {"date": date, "description": description, "action": action,
            "account_id": [], "debit": [], "credit": []}
    for name, debit, credit in rows:
        data["account_id"].append(ids.get(name, name))
        data["debit"].append(debit)
        data["credit"].append(credit)
    return data


def test_new_entry_form(client):
    resp = client.get("/entries/new")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert 'value="2026-12-13"' in html  # date defaults to today
    assert html.count('name="account_id"') == 2  # starts with two lines
    assert '<optgroup label="Expense">' in html and "Groceries" in html
    assert 'name="csrf_token"' in html


def test_save_and_post(client, ids, db_path):
    resp = client.post("/entries", data=entry_data(ids, [("Groceries", "54.20", ""), ("Checking", "", "54.20")]))
    assert resp.status_code == 303
    entry_url = resp.headers["Location"]
    assert re.search(r"/entries/\d+$", entry_url)
    assert count(db_path, "status = 'posted'") == 1
    page = client.get(entry_url).get_data(as_text=True)
    assert "Posted entry #1." in page and "Groceries at market" in page and "54.20" in page


def test_save_draft_even_when_unbalanced(client, ids, db_path):
    resp = client.post("/entries", data=entry_data(ids, [("Groceries", "50", ""), ("Checking", "", "45")], action="draft"))
    assert resp.status_code == 303
    assert count(db_path, "status = 'draft'") == 1
    page = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Saved draft #1" in page and "Draft" in page


def test_unbalanced_post_rerenders_and_saves_nothing(client, ids, db_path):
    resp = client.post("/entries", data=entry_data(ids, [("Groceries", "50", ""), ("Checking", "", "45")]))
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400
    assert "debits 50.00 ≠ credits 45.00 (difference 5.00)" in html
    assert 'value="Groceries at market"' in html and 'value="50"' in html and 'value="45"' in html
    assert count(db_path) == 0


def test_single_line_post_is_rejected(client, ids, db_path):
    resp = client.post("/entries", data=entry_data(ids, [("Groceries", "50", "")]))
    assert resp.status_code == 400 and "at least two lines" in resp.get_data(as_text=True)
    assert count(db_path) == 0


def test_row_errors_are_shown_next_to_the_row(client, ids, db_path):
    resp = client.post("/entries", data=entry_data(ids, [("Groceries", "1.234", ""), ("Checking", "", "1")]))
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400
    assert "isn&#39;t a valid amount" in html or "isn't a valid amount" in html
    assert 'aria-invalid="true"' in html
    assert count(db_path) == 0


def test_unknown_account_id_is_a_form_error(client, ids, db_path):
    resp = client.post("/entries", data=entry_data(ids, [("999", "1", ""), ("Checking", "", "1")]))
    assert resp.status_code == 400 and "no account with id 999" in resp.get_data(as_text=True)


def test_add_line_without_javascript(client, ids, db_path):
    data = entry_data(ids, [("Groceries", "10", ""), ("Checking", "", "")], action="add_line")
    resp = client.post("/entries", data=data)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert html.count('name="account_id"') == 3  # one more row
    assert 'value="10"' in html  # values kept
    assert "field-error" not in html  # no validation on "add line"
    assert count(db_path) == 0


def test_totals_shown_for_typed_amounts(client, ids):
    resp = client.post("/entries", data=entry_data(ids, [("Groceries", "50", ""), ("Checking", "", "45")]))
    html = resp.get_data(as_text=True)
    assert 'id="debit-total">₹50.00<' in html and 'id="credit-total">₹45.00<' in html
    assert "Difference ₹5.00" in html


def test_entry_detail_missing_is_404(client):
    assert client.get("/entries/999").status_code == 404


def test_new_entry_link_in_nav(client):
    assert 'href="/entries/new"' in client.get("/").get_data(as_text=True)
