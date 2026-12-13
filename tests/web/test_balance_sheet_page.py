"""Books › Balance sheet (DESIGN.md §12)."""

from datetime import date

import pytest

import ledger.entries
from ledger.accounts import list_accounts
from ledger.db import connect
from ledger.entries import Line, record_entry


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 13))


@pytest.fixture
def books(db_path):
    conn = connect(str(db_path))
    acc = {a.name: a.id for a in list_accounts(conn)}
    post = lambda d, desc, *lines: record_entry(conn, d, desc, list(lines))  # noqa: E731
    post("2026-10-01", "Opening", Line(acc["Checking"], debit=5000000), Line(acc["Opening Balance"], credit=5000000))
    post("2026-11-01", "Salary", Line(acc["Checking"], debit=8500000), Line(acc["Salary"], credit=8500000))
    post("2026-11-05", "Rent", Line(acc["Rent"], debit=2000000), Line(acc["Checking"], credit=2000000))
    post("2026-12-02", "Groceries", Line(acc["Groceries"], debit=300000), Line(acc["Credit Card"], credit=300000))
    conn.close()
    return acc


def section(html, key):
    start = html.index(f'<tbody class="sheet-{key}">')
    return html[start:html.index("</tbody>", start)]


def test_page_defaults_to_today(client, books):
    resp = client.get("/reports/balance-sheet")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Balance sheet <span class=\"muted\">as of 2026-12-13</span>" in html
    assert 'type="date" id="as_of" name="as_of" value="2026-12-13"' in html


def test_sections_list_accounts_and_totals(client, books):
    html = client.get("/reports/balance-sheet").get_data(as_text=True)
    assets, liabilities, equity = (section(html, k) for k in ("assets", "liabilities", "equity"))
    assert "Checking" in assets and "₹1,15,000.00" in assets and "Total assets" in assets
    assert "Credit Card" in liabilities and "₹3,000.00" in liabilities and "Total liabilities" in liabilities
    assert "Opening Balance" in equity and "₹50,000.00" in equity
    assert html.index("sheet-assets") < html.index("sheet-liabilities") < html.index("sheet-equity")


def test_earnings_to_date_under_equity(client, books):
    equity = section(client.get("/reports/balance-sheet").get_data(as_text=True), "equity")
    earn = equity[equity.index("Earnings to date"):]
    assert "₹62,000.00" in earn  # 85,000 − 20,000 − 3,000
    assert "not posted" in earn
    total = equity[equity.index("Total equity"):]
    assert "₹1,12,000.00" in total
    assert equity.index("Opening Balance") < equity.index("Earnings to date") < equity.index("Total equity")


def test_net_worth_and_balanced_check(client, books):
    html = client.get("/reports/balance-sheet").get_data(as_text=True)
    stats = html[html.index('<dl class="stats">'):html.index("</dl>")]
    assert "Net worth (assets − liabilities)" in stats and "₹1,12,000.00" in stats
    assert "✓ Assets equal liabilities plus equity" in html
    assert "Assets ₹1,15,000.00 = Liabilities ₹3,000.00 + Equity ₹1,12,000.00" in html
    tfoot = html[html.index("<tfoot>"):html.index("</tfoot>")]
    assert "Liabilities + equity" in tfoot and "₹1,15,000.00" in tfoot


def test_as_of_date_changes_the_figures(client, books):
    html = client.get("/reports/balance-sheet?as_of=2026-11-01").get_data(as_text=True)
    assert "as of 2026-11-01" in html
    assert "₹1,35,000.00" in section(html, "assets")  # before rent and groceries
    assert "₹85,000.00" in section(html, "equity")


def test_zero_balances_hidden_unless_asked(client, books):
    html = client.get("/reports/balance-sheet").get_data(as_text=True)
    assert "Savings" not in section(html, "assets")
    shown = client.get("/reports/balance-sheet?all=1").get_data(as_text=True)
    assert "Savings" in section(shown, "assets")


def test_empty_ledger_says_so_and_still_balances(client):
    html = client.get("/reports/balance-sheet").get_data(as_text=True)
    assert "No assets with a balance on 2026-12-13." in html
    assert "No liabilities with a balance" in html
    assert "Earnings to date" in section(html, "equity")
    assert "✓ Assets equal liabilities plus equity" in html


def test_unbalanced_sheet_shows_an_error(client, books, monkeypatch):
    from ledger.balance_sheet import BalanceSheet

    monkeypatch.setattr(BalanceSheet, "difference", property(lambda self: 500))
    html = client.get("/reports/balance-sheet").get_data(as_text=True)
    assert "Assets don't equal liabilities plus equity (off by ₹5.00)" in html
    assert 'role="alert"' in html


def test_accounts_link_to_the_journal(client, books):
    html = client.get("/reports/balance-sheet").get_data(as_text=True)
    assert f'/entries?account={books["Checking"]}' in html


@pytest.mark.parametrize("bad", ["2026-13-01", "yesterday"])
def test_bad_date_is_400(client, bad):
    resp = client.get(f"/reports/balance-sheet?as_of={bad}")
    assert resp.status_code == 400 and "not a valid date" in resp.get_data(as_text=True)


def test_viewing_posts_nothing(client, books, db_path):
    def count():
        conn = connect(str(db_path))
        try:
            return conn.execute("SELECT count(*) FROM journal_entries").fetchone()[0]
        finally:
            conn.close()

    before = count()
    client.get("/reports/balance-sheet")
    assert count() == before


def test_in_books_menu(client):
    html = client.get("/reports/balance-sheet").get_data(as_text=True)
    menu = html[html.index('<div class="nav-menu-list">'):html.index("</details>")]
    assert 'href="/reports/balance-sheet" aria-current="page">Balance sheet</a>' in menu
    assert '<summary class="is-current">Books</summary>' in html


def test_needs_sign_in(anon):
    assert anon.get("/reports/balance-sheet").status_code == 302
