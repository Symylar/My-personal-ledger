"""The monthly spending page."""

from datetime import date

import pytest

import ledger.entries
from ledger.db import connect
from ledger.entries import Line, record_entry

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
def books(conn, acc):
    def spend(day, category, amount):
        record_entry(conn, day, category, [Line(acc[category], debit=amount), Line(acc["Checking"], credit=amount)])

    spend("2026-11-05", "Groceries", 400000)
    spend("2026-11-06", "Dining Out", 150000)
    spend("2026-12-02", "Groceries", 500000)
    spend("2026-12-03", "Transport", 23000)
    return conn


def table(html):
    return html[html.index("<table"):html.index("</table>")]


def test_defaults_to_this_month(client, books):
    html = client.get("/spending").get_data(as_text=True)
    assert "December 2026" in html and "November 2026" in html
    t = table(html)
    assert t.index("Groceries") < t.index("Transport") < t.index("Dining Out")  # biggest first
    assert "₹5,000.00" in t and "₹4,000.00" in t and "₹230.00" in t


def test_total_and_change(client, books):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    t = table(html)
    tfoot = t[t.index("<tfoot>"):]
    assert "₹5,230.00" in tfoot and "₹5,500.00" in tfoot
    assert "▼ ₹270.00 (5%)" in tfoot
    assert "▲ ₹1,000.00 (25%)" in t  # groceries up
    assert "▲ ₹230.00<" in t  # transport: new, so no %


def test_other_month(client, books):
    html = client.get("/spending?month=2026-11").get_data(as_text=True)
    assert "Spending <span class=\"muted\">November 2026</span>" in html
    assert "₹5,500.00" in html and "October 2026" in html


def test_month_navigation(client, books):
    html = client.get("/spending?month=2026-11").get_data(as_text=True)
    assert "/spending?month=2026-10" in html and "/spending?month=2026-12" in html
    current = client.get("/spending").get_data(as_text=True)
    assert "/spending?month=2026-11" in current and "/spending?month=2027-01" not in current


def test_categories_link_to_the_journal(client, books, acc):
    assert f'/entries?account={acc["Groceries"]}' in client.get("/spending").get_data(as_text=True)


def test_empty_month(client):
    html = client.get("/spending?month=2020-01").get_data(as_text=True)
    assert "No spending in January 2020" in html


@pytest.mark.parametrize("month", ["2026-13", "abc", "2026-1"])
def test_bad_month_is_400(client, month):
    resp = client.get(f"/spending?month={month}")
    assert resp.status_code == 400 and "valid month" in resp.get_data(as_text=True)


def test_spending_link_in_nav(client):
    assert 'href="/spending"' in client.get("/").get_data(as_text=True)
