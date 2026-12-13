"""Expense settings: the default paid-from account."""

import sqlite3

import pytest

from ledger.accounts import create_account
from ledger.errors import AccountNotFoundError
from ledger.expenses import init_expense_schema
from ledger.expenses.errors import InvalidSettingError
from ledger.expenses.settings import (
    get_default_paid_from,
    paid_from_accounts,
    seed_default_paid_from,
    set_default_paid_from,
)
from ledger.seed import seed_chart_of_accounts


@pytest.fixture
def acc(conn):
    init_expense_schema(conn)
    seed_chart_of_accounts(conn)
    return {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}


def test_no_default_at_first(conn, acc):
    assert get_default_paid_from(conn) is None


@pytest.mark.parametrize("name", ["Checking", "Cash", "Credit Card"])
def test_set_and_get(conn, acc, name):
    set_default_paid_from(conn, acc[name])
    assert get_default_paid_from(conn) == acc[name]


def test_clear(conn, acc):
    set_default_paid_from(conn, acc["Cash"])
    set_default_paid_from(conn, None)
    assert get_default_paid_from(conn) is None


@pytest.mark.parametrize("name", ["Groceries", "Salary", "Opening Balance"])
def test_must_be_asset_or_liability(conn, acc, name):
    with pytest.raises(InvalidSettingError, match="asset or liability"):
        set_default_paid_from(conn, acc[name])
    assert get_default_paid_from(conn) is None


def test_unknown_account(conn, acc):
    with pytest.raises(AccountNotFoundError):
        set_default_paid_from(conn, 999)


def test_paid_from_accounts_lists_assets_then_liabilities(conn, acc):
    assert [a.name for a in paid_from_accounts(conn)] == ["Cash", "Checking", "Savings", "Credit Card", "Loans"]


def test_seed_sets_checking_once(conn, acc):
    assert seed_default_paid_from(conn) is True
    assert get_default_paid_from(conn) == acc["Checking"]
    set_default_paid_from(conn, acc["Cash"])
    assert seed_default_paid_from(conn) is False  # your choice is kept
    assert get_default_paid_from(conn) == acc["Cash"]


def test_seed_without_checking(conn):
    init_expense_schema(conn)
    create_account(conn, "Checking", "expense")  # odd, but yours
    assert seed_default_paid_from(conn) is False
    assert get_default_paid_from(conn) is None


# --- database backstop ------------------------------------------------------------

def test_db_rejects_wrong_type(conn, acc):
    with pytest.raises(sqlite3.IntegrityError, match="asset or liability"):
        conn.execute("UPDATE expense_settings SET default_paid_from_id = ?", (acc["Groceries"],))


def test_db_allows_only_one_settings_row(conn, acc):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO expense_settings (id) VALUES (2)")


def test_default_account_must_keep_its_type(conn, acc):
    set_default_paid_from(conn, acc["Cash"])
    with pytest.raises(sqlite3.IntegrityError, match="stay an asset or liability"):
        conn.execute("UPDATE accounts SET type = 'expense' WHERE id = ?", (acc["Cash"],))
    conn.execute("UPDATE accounts SET type = 'liability' WHERE id = ?", (acc["Cash"],))  # still fine
