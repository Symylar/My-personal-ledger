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


def statement(html):
    start = html.index('class="t statement"')
    return html[start:html.index("</table>", start)]


def section(html, name):
    """One tbody of the statement: "income" or "spend"."""
    t = statement(html)
    start = t.index(f'<tbody class="statement-{name}">')
    return t[start:t.index("</tbody>", start)]


def net_row(html):
    t = statement(html)
    return t[t.index("<tfoot>"):t.index("</tfoot>")]


@pytest.fixture
def earnings(books, acc):
    def earn(day, source, amount, into="Checking"):
        record_entry(books, day, source, [Line(acc[into], debit=amount), Line(acc[source], credit=amount)])

    earn("2026-11-01", "Salary", 8000000)
    earn("2026-12-01", "Salary", 8500000)
    earn("2026-12-20", "Interest", 12000, into="Savings")
    return books


def test_income_by_account_total_and_net(client, earnings):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    t = section(html, "income")
    assert t.index("Salary") < t.index("Interest")  # biggest first
    assert "₹85,000.00" in t and "₹80,000.00" in t and "₹120.00" in t
    total = t[t.index('class="total-row"'):]
    assert "Total income" in total and "₹85,120.00" in total and "₹80,000.00" in total
    net = net_row(html)
    assert "Net (income − spend)" in net
    assert "₹79,890.00" in net  # 85,120 − 5,230
    assert "₹74,500.00" in net  # November: 80,000 − 5,500
    assert 'class="change change-up good-up">▲ ₹5,000.00 (6%)' in t  # more salary is good news


def test_statement_is_one_table_with_one_header_row(client, earnings):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    assert html.count("<table") == 1
    t = statement(html)
    assert t.count("<thead>") == 1
    thead = t[t.index("<thead>"):t.index("</thead>")]
    assert thead.count("<tr>") == 1
    assert "Account" in thead and "December 2026" in thead and "November 2026" in thead and "Change" in thead
    assert 'income-table' not in html and 'id="income-heading"' in t  # no separate income card


def test_statement_order_income_then_spending_then_net(client, earnings):
    t = statement(client.get("/spending?month=2026-12").get_data(as_text=True))
    order = [">Income<", "Salary", "Total income", ">Spending<", "Groceries", "Total spending", "Net (income − spend)"]
    positions = [t.index(x) for x in order]
    assert positions == sorted(positions)
    assert t.rstrip().endswith("</tfoot>")  # net is the last row
    assert t.count('class="total-row"') == 2


def test_statement_spending_section_total(client, earnings):
    t = section(client.get("/spending?month=2026-12").get_data(as_text=True), "spend")
    total = t[t.index('class="total-row"'):]
    assert "Total spending" in total and "₹5,230.00" in total and "₹5,500.00" in total
    assert "▼ ₹270.00 (5%)" in total


def test_footnote_and_three_figures_kept(client, earnings):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    assert html.count('<div class="card">') == 3
    assert html.index("</dl>") < html.index('class="t statement"')  # figures above the statement
    assert "Posted entries only. Spend is net of refunds and reversals" in html
    assert html.index("</table>") < html.index("Posted entries only.")


def test_stat_cards_show_income_spend_and_net(client, earnings):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    stats = html[html.index('<dl class="stats">'):html.index("</dl>")]
    assert stats.index("Income in December 2026") < stats.index("Spent in December 2026") < stats.index("Net (income − spend)")
    assert "₹85,120.00" in stats and "₹5,230.00" in stats and "₹79,890.00" in stats
    assert "net-negative" not in stats


def test_negative_net_is_marked(client, books):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    stats = html[html.index('<dl class="stats">'):html.index("</dl>")]
    assert 'class="net-negative">-₹5,230.00' in stats  # spent with no income


def test_no_income_message(client, books):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    income = section(html, "income")
    assert "No income in December 2026 or November 2026" in income
    assert "Total income" in income and "₹0.00" in income
    assert "-₹5,230.00" in net_row(html) and "net-negative" in net_row(html)


def test_nav_calls_it_summary(client):
    html = client.get("/spending").get_data(as_text=True)
    assert 'href="/spending" aria-current="page">Summary</a>' in html


def test_defaults_to_this_month(client, books):
    html = client.get("/spending").get_data(as_text=True)
    assert "December 2026" in html and "November 2026" in html
    t = section(html, "spend")
    assert t.index("Groceries") < t.index("Transport") < t.index("Dining Out")  # biggest first
    assert "₹5,000.00" in t and "₹4,000.00" in t and "₹230.00" in t


def test_total_and_change(client, books):
    html = client.get("/spending?month=2026-12").get_data(as_text=True)
    t = section(html, "spend")
    total = t[t.index('class="total-row"'):]
    assert "₹5,230.00" in total and "₹5,500.00" in total
    assert "▼ ₹270.00 (5%)" in total
    assert "▲ ₹1,000.00 (25%)" in t  # groceries up
    assert "▲ ₹230.00<" in t  # transport: new, so no %


def test_other_month(client, books):
    html = client.get("/spending?month=2026-11").get_data(as_text=True)
    assert "Monthly summary <span class=\"muted\">November 2026</span>" in html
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
    assert "No spending in January 2020" in section(html, "spend")
    assert "No income in January 2020" in section(html, "income")
    assert "₹0.00" in net_row(html)


@pytest.mark.parametrize("month", ["2026-13", "abc", "2026-1"])
def test_bad_month_is_400(client, month):
    resp = client.get(f"/spending?month={month}")
    assert resp.status_code == 400 and "valid month" in resp.get_data(as_text=True)


def test_spending_link_in_nav(client):
    assert 'href="/spending"' in client.get("/").get_data(as_text=True)


# --- history ------------------------------------------------------------------------------

def test_history_page(client, books, acc):
    html = client.get("/spending/history").get_data(as_text=True)
    assert "January 2026 – December 2026" in html
    assert "<svg" in html and "<script" not in html
    assert html.count('class="bar-link"') == 12
    assert html.count('class="bar bar-spend"') == 2  # two months with spending
    assert html.count('class="bar bar-income"') == 0  # and no income
    assert "<title>December 2026: income ₹0.00, spend ₹5,230.00, net -₹5,230.00</title>" in html
    legend = html[html.index('class="chart-legend"'):html.index("</ul>", html.index('class="chart-legend"'))]
    assert "Income" in legend and "Spend" in legend and "Dec: ₹5,230.00" in legend  # latest month, labelled directly
    t = table(html)
    assert "Groceries" in t and "Dining Out" in t and "Transport" in t
    assert "₹10,730.00" in t  # 12-month total
    assert '/spending?month=2026-11' in html  # bars and headers link to the month


def test_history_shows_income_beside_spend(client, earnings):
    html = client.get("/spending/history").get_data(as_text=True)
    assert html.count('class="bar bar-income"') == 2 and html.count('class="bar bar-spend"') == 2
    assert "<title>December 2026: income ₹85,120.00, spend ₹5,230.00, net ₹79,890.00</title>" in html
    assert "12 months: income ₹1,65,120.00 · spend ₹10,730.00" in html
    t = table(html)
    tfoot = t[t.index("<tfoot>"):]
    income_row = tfoot[tfoot.index("Income"):tfoot.index("</tr>", tfoot.index("Income"))]
    assert "₹80,000.00" in income_row and "₹85,120.00" in income_row and "₹1,65,120.00" in income_row
    net_row = tfoot[tfoot.index(">Net<"):]
    assert "₹74,500.00" in net_row and "₹79,890.00" in net_row and "₹1,54,390.00" in net_row
    start = html.index('class="t history-table income-history"')
    income_table = html[start:html.index("</table>", start)]
    assert income_table.index("Salary") < income_table.index("Interest")


def test_history_negative_net_is_marked(client, books):
    html = client.get("/spending/history").get_data(as_text=True)
    t = table(html)
    assert '<td class="num net-negative">-₹5,230.00</td>' in t[t.index("<tfoot>"):]
    assert "No income in these 12 months" in html


def test_history_other_period(client, books):
    html = client.get("/spending/history?end=2026-06").get_data(as_text=True)
    assert "July 2025 – June 2026" in html and "No spending in these 12 months" in html
    assert "/spending/history?end=2025-06" in html and "/spending/history?end=2026-12" in html


def test_history_current_period_has_no_later_link(client):
    html = client.get("/spending/history").get_data(as_text=True)
    assert "Later" not in html


def test_history_bad_month(client):
    assert client.get("/spending/history?end=2026-13").status_code == 400


def test_history_link_in_nav(client):
    assert 'href="/spending/history"' in client.get("/").get_data(as_text=True)
