"""Navigation: Books menu and the new dashboard (quick add, this month's spend, recent entries)."""

from datetime import date

import pytest

import ledger.entries
from ledger.db import connect
from ledger.entries import Line, record_entry

TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)


def nav(html):
    return html[html.index('<nav class="nav"'):html.index("</nav>")]


def test_top_level_links(client):
    n = nav(client.get("/").get_data(as_text=True))
    for href in ['href="/"', 'href="/spending"', 'href="/spending/history"', 'href="/rules"', 'href="/settings"',
                 'href="/entries/new"']:
        assert href in n


def test_books_menu_holds_accounts_journal_trial_balance(client):
    n = nav(client.get("/").get_data(as_text=True))
    menu = n[n.index('<details class="nav-menu">'):n.index("</details>")]
    assert "<summary>Books</summary>" in menu
    assert 'href="/accounts"' in menu and 'href="/entries"' in menu and 'href="/reports/trial-balance"' in menu
    outside = n.replace(menu, "")
    assert 'href="/accounts"' not in outside and 'href="/entries"' not in outside


@pytest.mark.parametrize(
    "url, current",
    [("/", 'href="/" aria-current="page"'), ("/spending", 'href="/spending" aria-current="page"'),
     ("/spending/history", 'href="/spending/history" aria-current="page"'),
     ("/rules", 'href="/rules" aria-current="page"'), ("/settings", 'href="/settings" aria-current="page"')],
)
def test_current_page_marked(client, url, current):
    n = nav(client.get(url).get_data(as_text=True))
    assert current in n and '<summary class="is-current">' not in n


@pytest.mark.parametrize("url", ["/accounts", "/entries", "/reports/trial-balance", "/entries/new"])
def test_books_marked_current_for_books_pages(client, url):
    assert '<summary class="is-current">Books</summary>' in nav(client.get(url).get_data(as_text=True))


def test_nav_works_without_javascript(client):
    html = client.get("/").get_data(as_text=True)
    assert "<script" not in html


@pytest.fixture
def books(db_path):
    c = connect(str(db_path))
    acc = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM accounts")}

    def spend(day, category, amount):
        record_entry(c, day, category, [Line(acc[category], debit=amount), Line(acc["Checking"], credit=amount)])

    spend("2026-11-05", "Groceries", 400000)
    for i, (cat, amount) in enumerate([("Groceries", 300000), ("Rent", 2500000), ("Transport", 23000),
                                       ("Dining Out", 50000), ("Shopping", 90000), ("Health", 1000)]):
        spend(f"2026-12-{i + 1:02d}", cat, amount)
    yield acc
    c.close()


def test_dashboard_shows_this_months_spend(client, books):
    html = client.get("/").get_data(as_text=True)
    section = html[html.index('id="month-heading"'):]
    section = section[:section.index("</section>")]
    assert "Spent in December 2026" in section
    assert "₹29,640.00" in section  # total this month
    assert "▲ ₹25,640.00" in section and "November 2026 (₹4,000.00)" in section
    top = section[section.index("<tbody>"):]
    assert top.index("Rent") < top.index("Groceries") < top.index("Shopping")
    assert "Health" not in top  # top five only
    assert 'href="/spending"' in section


def test_dashboard_order_quick_add_then_month_then_recent(client, books):
    html = client.get("/").get_data(as_text=True)
    assert html.index("Quick add an expense") < html.index("Spent in December") < html.index("Recent entries")


def test_dashboard_empty_month(client):
    html = client.get("/").get_data(as_text=True)
    assert "Nothing spent yet this month" in html and "₹0.00" in html
