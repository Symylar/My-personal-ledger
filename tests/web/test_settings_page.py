"""The settings page."""

import pytest

from ledger.db import connect
from ledger.expenses.settings import get_default_paid_from, get_default_received_into, set_default_paid_from


@pytest.fixture
def conn(db_path, client):
    client.get("/")
    c = connect(str(db_path))
    yield c
    c.close()


@pytest.fixture
def acc(conn):
    return {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}


def test_page_lists_asset_and_liability_accounts(client):
    html = client.get("/settings").get_data(as_text=True)
    select = html[html.index('id="default_paid_from"'):html.index("</select>")]
    assert "Checking (asset)" in select and "Credit Card (liability)" in select
    assert "Groceries" not in select and "Salary" not in select
    assert "no default" in html


def test_settings_link_in_nav(client):
    assert 'href="/settings"' in client.get("/").get_data(as_text=True)


def test_save(client, conn, acc):
    resp = client.post("/settings", data={"default_paid_from": acc["Cash"]})
    assert resp.status_code == 303
    assert get_default_paid_from(conn) == acc["Cash"]
    html = client.get("/settings").get_data(as_text=True)
    assert "Settings saved" in html and f'<option value="{acc["Cash"]}" selected>' in html
    assert "Currently: <strong>Cash</strong>" in html


def test_clear(client, conn, acc):
    client.post("/settings", data={"default_paid_from": acc["Cash"]})
    client.post("/settings", data={"default_paid_from": ""})
    assert get_default_paid_from(conn) is None


@pytest.mark.parametrize("value", ["abc", "999"])
def test_bad_value(client, conn, value):
    resp = client.post("/settings", data={"default_paid_from": value})
    assert resp.status_code == 400 and 'role="alert"' in resp.get_data(as_text=True)
    assert get_default_paid_from(conn) is None


def test_wrong_type_refused(client, conn, acc):
    resp = client.post("/settings", data={"default_paid_from": acc["Groceries"]})
    assert resp.status_code == 400 and "asset or liability" in resp.get_data(as_text=True)


# --- received into (§10.4) -------------------------------------------------------------

def _select(html, name):
    start = html.index(f'id="{name}"')
    return html[start:html.index("</select>", start)]


def test_page_lists_asset_accounts_for_received_into(client):
    select = _select(client.get("/settings").get_data(as_text=True), "default_received_into")
    assert "Checking" in select and "Savings" in select and "Cash" in select
    assert "Credit Card" not in select and "Salary" not in select and "Groceries" not in select


def test_save_both(client, conn, acc):
    resp = client.post("/settings", data={"default_paid_from": acc["Credit Card"], "default_received_into": acc["Savings"]})
    assert resp.status_code == 303
    assert (get_default_paid_from(conn), get_default_received_into(conn)) == (acc["Credit Card"], acc["Savings"])
    html = client.get("/settings").get_data(as_text=True)
    assert "Currently: <strong>Credit Card</strong>" in html and "Currently: <strong>Savings</strong>" in html
    assert f'<option value="{acc["Savings"]}" selected>' in _select(html, "default_received_into")


def test_a_field_left_out_is_unchanged(client, conn, acc):
    client.post("/settings", data={"default_paid_from": acc["Cash"], "default_received_into": acc["Savings"]})
    client.post("/settings", data={"default_paid_from": acc["Checking"]})
    assert (get_default_paid_from(conn), get_default_received_into(conn)) == (acc["Checking"], acc["Savings"])


def test_clear_received_into(client, conn, acc):
    client.post("/settings", data={"default_received_into": acc["Savings"]})
    client.post("/settings", data={"default_received_into": ""})
    assert get_default_received_into(conn) is None


def test_received_into_wrong_type_saves_neither(client, conn, acc):
    set_default_paid_from(conn, acc["Checking"])
    resp = client.post("/settings", data={"default_paid_from": acc["Cash"], "default_received_into": acc["Credit Card"]})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400 and "income is received into an asset account" in html
    assert 'id="received-into-error"' in html and 'id="paid-from-error"' not in html
    assert get_default_paid_from(conn) == acc["Checking"]  # rolled back with the bad one
    assert get_default_received_into(conn) is None
    assert f'<option value="{acc["Cash"]}" selected>' in _select(html, "default_paid_from")  # your choice kept


def test_received_into_bad_value(client, conn):
    resp = client.post("/settings", data={"default_received_into": "abc"})
    assert resp.status_code == 400 and "Choose an account from the list" in resp.get_data(as_text=True)
