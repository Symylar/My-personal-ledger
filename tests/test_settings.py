"""Quick-add settings: the default paid-from and received-into accounts."""

import sqlite3

import pytest

from ledger.accounts import create_account
from ledger.errors import AccountNotFoundError
from ledger.expenses import init_expense_schema
from ledger.expenses.errors import InvalidSettingError
from ledger.expenses.settings import (
    effective_received_into,
    get_default_paid_from,
    get_default_received_into,
    paid_from_accounts,
    received_into_accounts,
    seed_default_paid_from,
    seed_default_received_into,
    set_default_paid_from,
    set_default_received_into,
)
from ledger.expenses.starter import seed_tracker_accounts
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


# --- received into (income, §10.4) -----------------------------------------------------

def test_no_received_into_default_at_first(conn, acc):
    assert get_default_received_into(conn) is None


@pytest.mark.parametrize("name", ["Checking", "Savings", "Cash"])
def test_received_into_set_and_get(conn, acc, name):
    set_default_received_into(conn, acc[name])
    assert get_default_received_into(conn) == acc[name]
    assert get_default_paid_from(conn) is None  # the two settings are separate


def test_received_into_clear(conn, acc):
    set_default_received_into(conn, acc["Cash"])
    set_default_received_into(conn, None)
    assert get_default_received_into(conn) is None


@pytest.mark.parametrize(
    "name, message",
    [
        ("Credit Card", "Credit Card is a liability account; income is received into an asset account"),
        ("Salary", "Salary is an income account"),
        ("Groceries", "Groceries is an expense account"),
        ("Opening Balance", "Opening Balance is an equity account"),
    ],
)
def test_received_into_must_be_an_asset(conn, acc, name, message):
    with pytest.raises(InvalidSettingError, match=message):
        set_default_received_into(conn, acc[name])
    assert get_default_received_into(conn) is None


def test_received_into_unknown_account(conn, acc):
    with pytest.raises(AccountNotFoundError):
        set_default_received_into(conn, 999)


def test_received_into_choices_are_asset_accounts(conn, acc):
    seed_tracker_accounts(conn)
    assert [a.name for a in received_into_accounts(conn)] == ["Cash", "Checking", "Gift Card", "Savings"]


def test_seed_default_received_into(conn, acc):
    assert seed_default_received_into(conn) is True
    assert get_default_received_into(conn) == acc["Checking"]
    set_default_received_into(conn, acc["Savings"])
    assert seed_default_received_into(conn) is False  # never overrides your choice
    assert get_default_received_into(conn) == acc["Savings"]


def test_seed_default_received_into_skips_missing_or_wrong_type(conn):
    init_expense_schema(conn)
    assert seed_default_received_into(conn) is False
    create_account(conn, "Checking", "liability")
    assert seed_default_received_into(conn) is False
    assert get_default_received_into(conn) is None


def test_db_rejects_non_asset_received_into(conn, acc):
    for name in ("Credit Card", "Salary"):
        with pytest.raises(sqlite3.IntegrityError, match="must be an asset account"):
            conn.execute("UPDATE income_settings SET default_received_into_id = ? WHERE id = 1", (acc[name],))
    conn.execute("DELETE FROM income_settings")
    with pytest.raises(sqlite3.IntegrityError, match="must be an asset account"):
        conn.execute("INSERT INTO income_settings (id, default_received_into_id) VALUES (1, ?)", (acc["Credit Card"],))


def test_db_has_one_income_settings_row(conn, acc):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO income_settings (id) VALUES (2)")


def test_received_into_account_must_stay_an_asset(conn, acc):
    set_default_received_into(conn, acc["Savings"])
    with pytest.raises(sqlite3.IntegrityError, match="stay an asset"):
        conn.execute("UPDATE accounts SET type = 'liability' WHERE id = ?", (acc["Savings"],))


def test_deleting_the_received_into_account_clears_the_setting(conn, acc):
    set_default_received_into(conn, acc["Savings"])
    conn.execute("DELETE FROM accounts WHERE id = ?", (acc["Savings"],))
    assert get_default_received_into(conn) is None


# --- effective received-into: falls back to an asset paid-from default -------------------

def test_effective_received_into_prefers_the_setting(conn, acc):
    set_default_paid_from(conn, acc["Checking"])
    set_default_received_into(conn, acc["Savings"])
    assert effective_received_into(conn) == acc["Savings"]


def test_effective_received_into_falls_back_to_an_asset_paid_from(conn, acc):
    bank = create_account(conn, "Bank", "asset")
    set_default_paid_from(conn, bank)
    assert get_default_received_into(conn) is None
    assert effective_received_into(conn) == bank


def test_effective_received_into_never_uses_a_credit_card(conn, acc):
    set_default_paid_from(conn, acc["Credit Card"])
    assert effective_received_into(conn) is None


def test_effective_received_into_with_nothing_set(conn, acc):
    assert effective_received_into(conn) is None
