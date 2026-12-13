from datetime import date

import pytest

import ledger.entries
from ledger.db import connect
from ledger.entries import Line, create_draft, get_entry, record_entry

TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)


@pytest.fixture
def conn(db_path):
    c = connect(str(db_path))
    yield c
    c.close()


@pytest.fixture
def acc(conn):
    return {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}


@pytest.fixture
def draft(conn, acc):
    return create_draft(conn, "2026-12-12", "Electricity bill",
                        [Line(acc["Utilities"], debit=8540), Line(acc["Credit Card"], credit=8540)])


@pytest.fixture
def unbalanced(conn, acc):
    return create_draft(conn, "2026-12-12", "Half done",
                        [Line(acc["Utilities"], debit=100), Line(acc["Credit Card"], credit=90)])


@pytest.fixture
def posted(conn, acc):
    return record_entry(conn, "2026-01-05", "Groceries at market",
                        [Line(acc["Groceries"], debit=4520), Line(acc["Checking"], credit=4520)])


def snapshot(conn):
    return ([tuple(r) for r in conn.execute("SELECT * FROM journal_entries ORDER BY id")],
            [tuple(r) for r in conn.execute("SELECT * FROM journal_lines ORDER BY id")])


# --- what each page offers ----------------------------------------------------

def test_draft_page_offers_post_edit_delete(client, draft):
    html = client.get(f"/entries/{draft}").get_data(as_text=True)
    assert f"/entries/{draft}/post" in html and f"/entries/{draft}/edit" in html
    assert f"/entries/{draft}/delete" in html and "Reverse entry" not in html


def test_posted_page_offers_only_reverse(client, posted):
    html = client.get(f"/entries/{posted}").get_data(as_text=True)
    assert f"/entries/{posted}/reverse" in html and "dated today (2026-12-13)" in html
    assert f"/entries/{posted}/edit" not in html and f"/entries/{posted}/delete" not in html
    assert ">Post<" not in html


def test_reversed_page_offers_nothing(client, posted):
    client.post(f"/entries/{posted}/reverse", data={})
    html = client.get(f"/entries/{posted}").get_data(as_text=True)
    assert "Reversed by" in html and f"/entries/{posted}/reverse" not in html


# --- post ---------------------------------------------------------------------

def test_post_a_draft(client, conn, draft):
    resp = client.post(f"/entries/{draft}/post")
    assert resp.status_code == 303
    assert get_entry(conn, draft).is_posted
    assert "It can no longer be changed" in client.get(resp.headers["Location"]).get_data(as_text=True)


def test_post_unbalanced_draft_shows_why(client, conn, unbalanced):
    resp = client.post(f"/entries/{unbalanced}/post")
    assert resp.status_code == 400
    assert "Couldn&#39;t post: debits 1.00 ≠ credits 0.90" in resp.get_data(as_text=True) or \
        "Couldn't post: debits 1.00 ≠ credits 0.90" in resp.get_data(as_text=True)
    assert not get_entry(conn, unbalanced).is_posted


def test_post_already_posted_is_409(client, posted):
    assert client.post(f"/entries/{posted}/post").status_code == 409


def test_post_missing_is_404(client):
    assert client.post("/entries/999/post").status_code == 404


# --- delete --------------------------------------------------------------------

def test_delete_a_draft(client, conn, draft):
    resp = client.post(f"/entries/{draft}/delete")
    assert resp.status_code == 303
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0
    assert f"Deleted draft #{draft}." in client.get(resp.headers["Location"], follow_redirects=True).get_data(as_text=True)


def test_delete_posted_is_409_and_changes_nothing(client, conn, posted):
    before = snapshot(conn)
    resp = client.post(f"/entries/{posted}/delete")
    assert resp.status_code == 409 and "reverse it instead" in resp.get_data(as_text=True)
    assert snapshot(conn) == before


# --- reverse -------------------------------------------------------------------

def test_reverse_is_dated_today_not_the_original_date(client, conn, posted):
    resp = client.post(f"/entries/{posted}/reverse", data={"description": ""})
    assert resp.status_code == 303
    new_id = int(resp.headers["Location"].rsplit("/", 1)[1])
    rev = get_entry(conn, new_id)
    assert rev.entry_date == "2026-12-13" != get_entry(conn, posted).entry_date
    assert rev.reverses_entry_id == posted
    assert rev.description == f"Reversal of #{posted}: Groceries at market"


def test_reverse_with_custom_description(client, conn, posted):
    resp = client.post(f"/entries/{posted}/reverse", data={"description": "Wrong amount"})
    new_id = int(resp.headers["Location"].rsplit("/", 1)[1])
    assert get_entry(conn, new_id).description == "Wrong amount"


def test_reverse_form_has_no_date_field(client, posted):
    html = client.get(f"/entries/{posted}").get_data(as_text=True)
    reverse_form = html[html.index(f"/entries/{posted}/reverse"):]
    reverse_form = reverse_form[: reverse_form.index("</form>")]
    assert 'type="date"' not in reverse_form and 'name="date"' not in reverse_form


def test_reverse_twice_is_409(client, posted):
    client.post(f"/entries/{posted}/reverse")
    resp = client.post(f"/entries/{posted}/reverse")
    assert resp.status_code == 409 and "already reversed" in resp.get_data(as_text=True)


def test_reverse_a_draft_is_409(client, draft):
    assert client.post(f"/entries/{draft}/reverse").status_code == 409


# --- edit ----------------------------------------------------------------------

def test_edit_form_is_prefilled(client, acc, draft):
    html = client.get(f"/entries/{draft}/edit").get_data(as_text=True)
    assert 'value="Electricity bill"' in html and 'value="85.40"' in html
    assert f'<option value="{acc["Utilities"]}" selected>' in html


def test_edit_posted_is_409(client, posted):
    assert client.get(f"/entries/{posted}/edit").status_code == 409


def test_post_edit_to_posted_entry_is_409_and_changes_nothing(client, conn, acc, posted):
    before = snapshot(conn)
    resp = client.post(f"/entries/{posted}/edit", data={
        "date": "2026-01-05", "description": "Edited", "action": "draft",
        "account_id": [acc["Groceries"], acc["Checking"]], "debit": ["1", ""], "credit": ["", "1"]})
    assert resp.status_code == 409
    assert snapshot(conn) == before


def test_save_edited_draft(client, conn, acc, draft):
    resp = client.post(f"/entries/{draft}/edit", data={
        "date": "2026-12-11", "description": "Electricity (Nov)", "action": "draft",
        "account_id": [acc["Utilities"], acc["Checking"]], "debit": ["90.10", ""], "credit": ["", "90.10"]})
    assert resp.status_code == 303
    e = get_entry(conn, draft)
    assert (e.entry_date, e.description, e.total_debit, e.status) == ("2026-12-11", "Electricity (Nov)", 9010, "draft")


def test_edit_and_post_together(client, conn, acc, unbalanced):
    resp = client.post(f"/entries/{unbalanced}/edit", data={
        "date": "2026-12-12", "description": "Fixed", "action": "post",
        "account_id": [acc["Utilities"], acc["Credit Card"]], "debit": ["1", ""], "credit": ["", "1"]})
    assert resp.status_code == 303 and get_entry(conn, unbalanced).is_posted


def test_edit_and_post_unbalanced_saves_nothing(client, conn, acc, draft):
    before = get_entry(conn, draft)
    resp = client.post(f"/entries/{draft}/edit", data={
        "date": "2026-12-12", "description": "Changed", "action": "post",
        "account_id": [acc["Utilities"], acc["Credit Card"]], "debit": ["5", ""], "credit": ["", "4"]})
    assert resp.status_code == 400 and "difference 1.00" in resp.get_data(as_text=True)
    assert get_entry(conn, draft) == before  # the edit was rolled back too
