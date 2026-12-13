"""The settings page."""

import pytest

from ledger.db import connect
from ledger.expenses.settings import get_default_paid_from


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
