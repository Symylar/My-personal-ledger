"""Spending reports: months, the monthly summary."""

from datetime import date

import pytest

import ledger.entries
from ledger.entries import Line, create_draft, record_entry, reverse_entry
from ledger.expenses.errors import InvalidMonthError
from ledger.expenses.spending import (
    month_label,
    monthly_summary,
    parse_month,
    percent_change,
    shift_month,
)
from ledger.seed import seed_chart_of_accounts


@pytest.fixture
def acc(conn):
    seed_chart_of_accounts(conn)
    return {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}


def spend(conn, acc, day, category, amount, paid_from="Checking"):
    return record_entry(conn, day, f"{category} {amount}",
                        [Line(acc[category], debit=amount), Line(acc[paid_from], credit=amount)])


def refund(conn, acc, day, category, amount):
    return record_entry(conn, day, f"Refund {category}",
                        [Line(acc["Checking"], debit=amount), Line(acc[category], credit=amount)])


# --- months --------------------------------------------------------------------------

@pytest.mark.parametrize("value, month", [("2026-12", "2026-12"), (" 2026-01 ", "2026-01"), (date(2026, 3, 9), "2026-03")])
def test_parse_month(value, month):
    assert parse_month(value) == month


@pytest.mark.parametrize("value", ["2026-13", "2026-00", "2026-1", "26-12", "2026/12", "", "december", None, 202612])
def test_bad_months(value):
    with pytest.raises(InvalidMonthError):
        parse_month(value)


@pytest.mark.parametrize(
    "month, n, expected",
    [("2026-12", 1, "2027-01"), ("2026-01", -1, "2025-12"), ("2026-06", -11, "2025-07"), ("2026-06", 0, "2026-06")],
)
def test_shift_month(month, n, expected):
    assert shift_month(month, n) == expected


def test_month_label():
    assert month_label("2026-12") == "December 2026"


@pytest.mark.parametrize(
    "current, previous, expected",
    [(150, 100, 50), (50, 100, -50), (100, 100, 0), (1, 3, -67), (2, 3, -33), (100, 0, None), (100, -20, None)],
)
def test_percent_change(current, previous, expected):
    assert percent_change(current, previous) == expected


# --- the monthly summary ---------------------------------------------------------------

def test_spend_per_category_with_previous_month(conn, acc):
    spend(conn, acc, "2026-11-03", "Groceries", 400000)
    spend(conn, acc, "2026-11-20", "Dining Out", 150000)
    spend(conn, acc, "2026-12-01", "Groceries", 300000)
    spend(conn, acc, "2026-12-31", "Groceries", 200000)
    spend(conn, acc, "2026-12-13", "Transport", 23000, paid_from="Cash")
    s = monthly_summary(conn, "2026-12")
    assert s.month == "2026-12" and s.previous_month == "2026-11"
    assert [(r.name, r.amount, r.previous) for r in s.rows] == [
        ("Groceries", 500000, 400000),
        ("Transport", 23000, 0),
        ("Dining Out", 0, 150000),
    ]
    assert (s.total, s.previous_total, s.change) == (523000, 550000, -27000)
    assert s.percent == -5
    groceries = s.rows[0]
    assert groceries.change == 100000 and groceries.percent == 25
    assert s.rows[1].percent is None  # nothing last month to compare with


def test_month_boundaries(conn, acc):
    spend(conn, acc, "2026-11-30", "Groceries", 1)
    spend(conn, acc, "2026-12-01", "Groceries", 10)
    spend(conn, acc, "2026-12-31", "Groceries", 100)
    spend(conn, acc, "2027-01-01", "Groceries", 1000)
    assert monthly_summary(conn, "2026-12").total == 110


def test_drafts_never_count(conn, acc):
    create_draft(conn, "2026-12-05", "Draft", [Line(acc["Groceries"], debit=999), Line(acc["Checking"], credit=999)])
    assert monthly_summary(conn, "2026-12").rows == ()


def test_only_expense_accounts(conn, acc):
    record_entry(conn, "2026-12-01", "Salary", [Line(acc["Checking"], debit=5000000), Line(acc["Salary"], credit=5000000)])
    record_entry(conn, "2026-12-02", "Card bill", [Line(acc["Credit Card"], debit=100), Line(acc["Checking"], credit=100)])
    assert monthly_summary(conn, "2026-12").total == 0


def test_net_of_refunds(conn, acc):
    spend(conn, acc, "2026-12-02", "Shopping", 500000)
    refund(conn, acc, "2026-12-09", "Shopping", 120000)
    (row,) = monthly_summary(conn, "2026-12").rows
    assert row.amount == 380000


def test_reversal_counts_in_the_month_it_is_made(conn, acc, monkeypatch):
    original = spend(conn, acc, "2026-11-28", "Dining Out", 80000)
    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 2))
    reverse_entry(conn, original)
    assert monthly_summary(conn, "2026-11").total == 80000  # November is history: unchanged
    december = monthly_summary(conn, "2026-12")
    assert december.total == -80000 and december.rows[0].amount == -80000


def test_reversal_in_the_same_month_cancels_out(conn, acc, monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 20))
    reverse_entry(conn, spend(conn, acc, "2026-12-02", "Dining Out", 80000))
    s = monthly_summary(conn, "2026-12")
    assert s.total == 0 and s.rows == ()  # nothing to show


def test_empty_month(conn, acc):
    s = monthly_summary(conn, "2026-12")
    assert s.rows == () and s.total == 0 and s.percent is None


def test_accepts_a_date(conn, acc):
    spend(conn, acc, "2026-12-02", "Groceries", 100)
    assert monthly_summary(conn, date(2026, 12, 25)).total == 100


def test_amounts_are_ints(conn, acc):
    spend(conn, acc, "2026-12-02", "Groceries", 5420)
    s = monthly_summary(conn, "2026-12")
    assert type(s.total) is int and all(type(r.amount) is int for r in s.rows)


# --- the 12-month history -----------------------------------------------------------------

from ledger.expenses.spending import spending_history  # noqa: E402


def test_history_months_and_totals(conn, acc):
    spend(conn, acc, "2026-01-10", "Groceries", 100)
    spend(conn, acc, "2026-06-10", "Groceries", 200)
    spend(conn, acc, "2026-06-11", "Rent", 5000)
    spend(conn, acc, "2026-12-01", "Dining Out", 30)
    spend(conn, acc, "2025-12-31", "Groceries", 99999)  # 13 months back: outside
    h = spending_history(conn, "2026-12")
    assert h.months == tuple(f"2026-{m:02d}" for m in range(1, 13))
    assert h.totals == (100, 0, 0, 0, 0, 5200, 0, 0, 0, 0, 0, 30)
    assert h.total == 5330
    assert [(c.name, c.total) for c in h.categories] == [("Rent", 5000), ("Groceries", 300), ("Dining Out", 30)]
    assert h.categories[1].amounts == (100, 0, 0, 0, 0, 200, 0, 0, 0, 0, 0, 0)


def test_history_crosses_years(conn, acc):
    h = spending_history(conn, "2026-03", months=12)
    assert h.months[0] == "2025-04" and h.months[-1] == "2026-03"


def test_history_matches_monthly_summaries(conn, acc, monkeypatch):
    spend(conn, acc, "2026-11-03", "Groceries", 400000)
    original = spend(conn, acc, "2026-11-20", "Dining Out", 150000)
    refund(conn, acc, "2026-12-05", "Groceries", 1000)
    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 9))
    reverse_entry(conn, original)
    create_draft(conn, "2026-12-01", "Draft", [Line(acc["Rent"], debit=5), Line(acc["Checking"], credit=5)])
    h = spending_history(conn, "2026-12")
    for month, total in zip(h.months, h.totals):
        assert monthly_summary(conn, month).total == total


def test_history_empty_and_bad_input(conn, acc):
    h = spending_history(conn, "2026-12")
    assert h.categories == () and h.totals == (0,) * 12
    with pytest.raises(InvalidMonthError):
        spending_history(conn, "2026-12", months=0)
    with pytest.raises(InvalidMonthError):
        spending_history(conn, "nope")


# --- income and net (§10.6) -------------------------------------------------------------

def earn(conn, acc, day, source, amount, into="Checking"):
    return record_entry(conn, day, f"{source} {amount}",
                        [Line(acc[into], debit=amount), Line(acc[source], credit=amount)])


def test_income_per_account_with_previous_month(conn, acc):
    earn(conn, acc, "2026-11-01", "Salary", 8000000)
    earn(conn, acc, "2026-12-01", "Salary", 8500000)
    earn(conn, acc, "2026-12-20", "Interest", 12000, into="Savings")
    spend(conn, acc, "2026-12-03", "Groceries", 500000)
    s = monthly_summary(conn, "2026-12")
    assert [(r.name, r.amount, r.previous) for r in s.income_rows] == [
        ("Salary", 8500000, 8000000), ("Interest", 12000, 0)]  # biggest first
    assert (s.income_total, s.previous_income_total, s.income_change) == (8512000, 8000000, 512000)
    assert s.total == 500000  # spend is unaffected by income
    assert s.net == 8012000 and s.previous_net == 8000000


def test_net_can_be_negative(conn, acc):
    earn(conn, acc, "2026-12-01", "Other Income", 100000)
    spend(conn, acc, "2026-12-03", "Rent", 2500000)
    assert monthly_summary(conn, "2026-12").net == -2400000


def test_income_counts_posted_income_accounts_only(conn, acc):
    create_draft(conn, "2026-12-05", "Draft pay", [Line(acc["Checking"], debit=9), Line(acc["Salary"], credit=9)])
    record_entry(conn, "2026-12-01", "Opening", [Line(acc["Checking"], debit=500), Line(acc["Opening Balance"], credit=500)])
    record_entry(conn, "2026-12-02", "Loan", [Line(acc["Checking"], debit=700), Line(acc["Loans"], credit=700)])
    s = monthly_summary(conn, "2026-12")
    assert s.income_rows == () and s.income_total == 0 and s.net == 0


def test_income_reversal_counts_in_the_month_it_is_made(conn, acc, monkeypatch):
    entry = earn(conn, acc, "2026-11-30", "Salary", 8000000)
    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 13))
    reverse_entry(conn, entry)
    assert monthly_summary(conn, "2026-11").income_total == 8000000  # history unchanged
    december = monthly_summary(conn, "2026-12")
    assert december.income_total == -8000000 and december.net == -8000000


def test_income_amounts_are_ints(conn, acc):
    earn(conn, acc, "2026-12-01", "Salary", 123)
    s = monthly_summary(conn, "2026-12")
    assert all(type(v) is int for v in (s.income_total, s.previous_income_total, s.net, s.income_rows[0].amount))


def test_history_has_income_beside_spend(conn, acc):
    earn(conn, acc, "2026-11-01", "Salary", 8000000)
    earn(conn, acc, "2026-12-01", "Salary", 8500000)
    earn(conn, acc, "2026-12-15", "Interest", 5000)
    spend(conn, acc, "2026-12-03", "Groceries", 500000)
    h = spending_history(conn, "2026-12")
    assert h.income_totals[-2:] == (8000000, 8505000) and h.income_totals[:10] == (0,) * 10
    assert [(c.name, c.total) for c in h.income_categories] == [("Salary", 16500000), ("Interest", 5000)]
    assert h.income_total == 16505000 and h.total == 500000
    assert h.nets[-2:] == (8000000, 8005000) and h.net_total == 16005000


def test_history_income_matches_monthly_summaries(conn, acc):
    earn(conn, acc, "2026-10-01", "Salary", 100)
    earn(conn, acc, "2026-12-01", "Other Income", 300)
    h = spending_history(conn, "2026-12", months=3)
    for month, income in zip(h.months, h.income_totals):
        assert monthly_summary(conn, month).income_total == income
