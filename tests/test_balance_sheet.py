"""ledger.balance_sheet (DESIGN.md §12)."""

from datetime import date

import pytest

import ledger.entries
from ledger.balance_sheet import balance_sheet
from ledger.entries import Line, create_draft, record_entry, reverse_entry
from ledger.errors import InvalidEntryError
from ledger.reports import totals_by_type

TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)


@pytest.fixture
def books(conn, acct):
    """Opening balance, salary, rent, groceries on the card, part of the card paid."""
    post = lambda d, desc, *lines: record_entry(conn, d, desc, list(lines))  # noqa: E731
    post("2026-10-01", "Opening", Line(acct["Checking"], debit=50000_00), Line(acct["Opening Balance"], credit=50000_00))
    post("2026-11-01", "Salary", Line(acct["Checking"], debit=85000_00), Line(acct["Salary"], credit=85000_00))
    post("2026-11-05", "Rent", Line(acct["Rent"], debit=20000_00), Line(acct["Checking"], credit=20000_00))
    post("2026-12-02", "Groceries", Line(acct["Groceries"], debit=3000_00), Line(acct["Credit Card"], credit=3000_00))
    post("2026-12-10", "Card bill", Line(acct["Credit Card"], debit=1000_00), Line(acct["Checking"], credit=1000_00))
    return conn


def names(rows):
    return {b.name: b.balance for b in rows}


def test_sections_and_totals(books):
    bs = balance_sheet(books, "2026-12-13")
    assert names(bs.assets) == {"Checking": 114000_00}
    assert names(bs.liabilities) == {"Credit Card": 2000_00}
    assert names(bs.equity) == {"Opening Balance": 50000_00}
    assert bs.total_assets == 114000_00
    assert bs.total_liabilities == 2000_00


def test_earnings_to_date_is_income_minus_expenses(books):
    bs = balance_sheet(books, "2026-12-13")
    assert bs.earnings_to_date == 85000_00 - 20000_00 - 3000_00
    assert bs.total_equity == 50000_00 + 62000_00


def test_net_worth_and_check(books):
    bs = balance_sheet(books, "2026-12-13")
    assert bs.net_worth == 112000_00
    assert bs.liabilities_and_equity == 114000_00
    assert bs.difference == 0 and bs.is_balanced
    assert bs.net_worth == bs.total_equity


def test_as_of_excludes_later_entries(books):
    bs = balance_sheet(books, "2026-11-30")
    assert names(bs.assets) == {"Checking": 115000_00}
    assert names(bs.liabilities) == {"Credit Card": 0}
    assert bs.earnings_to_date == 65000_00
    assert bs.is_balanced


def test_as_of_defaults_to_today(books):
    bs = balance_sheet(books)
    assert bs.as_of == "2026-12-13"
    assert bs == balance_sheet(books, TODAY)


def test_before_any_entry_everything_is_zero(books):
    bs = balance_sheet(books, "2026-01-01")
    assert bs.total_assets == bs.total_liabilities == bs.total_equity == bs.earnings_to_date == 0
    assert bs.is_balanced


def test_drafts_do_not_count(books, acct):
    create_draft(books, "2026-12-11", "Draft", [Line(acct["Groceries"], debit=500_00), Line(acct["Checking"], credit=500_00)])
    assert balance_sheet(books).total_assets == 114000_00


def test_reversal_counts_on_its_own_date(books, acct):
    rent_id = books.execute("SELECT id FROM journal_entries WHERE description = 'Rent'").fetchone()[0]
    reverse_entry(books, rent_id)  # dated today, 2026-12-13
    assert balance_sheet(books, "2026-12-12").earnings_to_date == 62000_00
    assert balance_sheet(books, "2026-12-13").earnings_to_date == 82000_00
    assert balance_sheet(books, "2026-12-13").is_balanced


def test_no_closing_entry_is_posted(books):
    before = books.execute("SELECT count(*) FROM journal_entries").fetchone()[0]
    balance_sheet(books)
    assert books.execute("SELECT count(*) FROM journal_entries").fetchone()[0] == before
    assert balance_sheet(books) == balance_sheet(books)  # and nothing changed


def test_agrees_with_totals_by_type(books):
    totals = totals_by_type(books, "2026-12-13")
    bs = balance_sheet(books, "2026-12-13")
    assert bs.total_assets == totals["asset"]
    assert bs.total_liabilities == totals["liability"]
    assert bs.earnings_to_date == totals["income"] - totals["expense"]


def test_a_loss_makes_earnings_negative(conn, acct):
    record_entry(conn, "2026-12-01", "Opening", [Line(acct["Checking"], debit=1000_00), Line(acct["Opening Balance"], credit=1000_00)])
    record_entry(conn, "2026-12-02", "Rent", [Line(acct["Rent"], debit=1500_00), Line(acct["Credit Card"], credit=1500_00)])
    bs = balance_sheet(conn)
    assert bs.earnings_to_date == -1500_00
    assert bs.net_worth == -500_00 and bs.is_balanced


def test_zero_balance_accounts_are_listed(conn, acct):
    bs = balance_sheet(conn)
    assert names(bs.assets) == {"Checking": 0}
    assert set(names(bs.liabilities)) == {"Credit Card"}


@pytest.mark.parametrize("bad", ["2026-13-01", "13/12/2026", "soon"])
def test_bad_as_of_is_refused(books, bad):
    with pytest.raises(InvalidEntryError):
        balance_sheet(books, bad)
