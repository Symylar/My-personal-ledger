from datetime import date

import pytest

import ledger.entries
from ledger.db import connect
from ledger.entries import Line, create_draft, record_entry, reverse_entry
from ledger.reports import totals_by_type, trial_balance


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 13))


@pytest.fixture
def books(db_path):
    conn = connect(str(db_path))
    a = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}
    ids = {
        "opening": record_entry(conn, "2026-12-01", "Opening balance",
                                [Line(a["Checking"], debit=500000), Line(a["Opening Balance"], credit=500000)]),
        "salary": record_entry(conn, "2026-12-02", "Salary",
                               [Line(a["Checking"], debit=420000), Line(a["Salary"], credit=420000)]),
        "groceries": record_entry(conn, "2026-12-10", "Groceries at market",
                                  [Line(a["Groceries"], debit=4520), Line(a["Checking"], credit=4520)]),
        "draft": create_draft(conn, "2026-12-12", "Electricity bill",
                              [Line(a["Utilities"], debit=8540), Line(a["Credit Card"], credit=8540)]),
    }
    ids["reversal"] = reverse_entry(conn, ids["groceries"])
    yield conn, a, ids
    conn.close()


def table(html):
    """Just the results table body, so dropdown options don't count."""
    return html.split("<tbody>")[1].split("</tbody>")[0]


# --- Journal ---------------------------------------------------------------

def test_journal_lists_all_newest_first(client, books):
    html = table(client.get("/entries").get_data(as_text=True))
    order = [html.index(t) for t in [">Reversal of #3", ">Electricity bill<", ">Groceries at market<", ">Salary<", ">Opening balance<"]]
    assert order == sorted(order)
    assert "reversed by #5" in html and "reverses #3" in html


def test_journal_status_filter(client, books):
    html = table(client.get("/entries?status=draft").get_data(as_text=True))
    assert "Electricity bill" in html and "Salary" not in html
    html = table(client.get("/entries?status=posted").get_data(as_text=True))
    assert "Electricity bill" not in html and "Salary" in html


def test_journal_account_filter(client, books):
    _, a, _ = books
    html = client.get(f"/entries?account={a['Groceries']}").get_data(as_text=True)
    assert "Journal: Groceries" in html
    assert "Groceries at market" in table(html) and "Salary" not in table(html)


def test_journal_bad_filters_are_400(client, books):
    assert client.get("/entries?status=void").status_code == 400
    assert client.get("/entries?account=abc").status_code == 400


def test_journal_shows_draft_count_tab(client, books):
    assert "Drafts (1)" in client.get("/entries").get_data(as_text=True)


def test_delete_draft_lands_on_journal(client, books):
    _, _, ids = books
    resp = client.post(f"/entries/{ids['draft']}/delete", follow_redirects=True)
    assert resp.request.path == "/entries" and "Deleted draft" in resp.get_data(as_text=True)


# --- Dashboard ---------------------------------------------------------------

def test_accounts_page_totals_match_reports(client, books):
    # The totals by type and the books-balance check moved from the dashboard to Books > Accounts.
    conn, _, _ = books
    t = totals_by_type(conn)
    html = client.get("/accounts").get_data(as_text=True)
    assert "<dt>Assets</dt><dd>₹9,200.00</dd>" in html and t["asset"] == 920000
    assert "<dt>Income</dt><dd>₹4,200.00</dd>" in html
    assert "<dt>Expenses</dt><dd>₹0.00</dd>" in html  # groceries reversed; draft not counted
    assert "The books balance" in html


def test_dashboard_drafts_callout_and_recent_entries(client, books):
    html = client.get("/").get_data(as_text=True)
    assert "1 draft waiting to be posted" in html and "/entries?status=draft" in html
    assert html.count('<td class="num muted">') == 5  # five recent entries


def test_dashboard_without_drafts_has_no_callout(client, books):
    _, _, ids = books
    client.post(f"/entries/{ids['draft']}/delete")
    assert "waiting to be posted" not in client.get("/").get_data(as_text=True)


# --- Trial balance -----------------------------------------------------------

def test_trial_balance_page_matches_library(client, books):
    conn, _, _ = books
    tb = trial_balance(conn)
    html = client.get("/reports/trial-balance").get_data(as_text=True)
    assert "✓ Balanced" in html and tb.total_debit == 920000
    assert html.count("9,200.00") >= 3  # checking row + both totals
    assert "Groceries" not in html.split("<tbody>")[1].split("</tbody>")[0]  # zero row hidden


def test_trial_balance_show_zero_rows(client, books):
    html = client.get("/reports/trial-balance?all=1").get_data(as_text=True)
    assert "Groceries" in html and "Phone &amp; Internet" in html


def test_trial_balance_as_of(client, books):
    html = client.get("/reports/trial-balance?as_of=2026-12-01").get_data(as_text=True)
    assert "as of 2026-12-01" in html and "5,000.00" in html and "4,200.00" not in html


def test_trial_balance_bad_date_is_400(client, books):
    assert client.get("/reports/trial-balance?as_of=31/12/2026").status_code == 400


def test_nav_has_every_page(client):
    html = client.get("/").get_data(as_text=True)
    for href in ['href="/accounts"', 'href="/entries"', 'href="/reports/trial-balance"', 'href="/entries/new"']:
        assert href in html


@pytest.mark.parametrize("path", ["/", "/accounts", "/entries", "/entries/new", "/reports/trial-balance"])
def test_every_page_returns_200(client, path):
    assert client.get(path).status_code == 200


def test_dashboard_no_longer_shows_type_totals(client, books):
    html = client.get("/").get_data(as_text=True)
    assert "<dt>Assets</dt>" not in html and "The books balance" not in html
