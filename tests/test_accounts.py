import sqlite3

import pytest

from ledger.accounts import (
    ACCOUNT_TYPES,
    Account,
    create_account,
    get_account,
    get_account_by_name,
    list_accounts,
)
from ledger.errors import AccountNotFoundError, InvalidAccountError


@pytest.mark.parametrize("type_", ACCOUNT_TYPES)
def test_each_of_the_five_types_is_accepted(conn, type_):
    account_id = create_account(conn, f"Some {type_}", type_)
    assert get_account(conn, account_id) == Account(account_id, f"Some {type_}", type_)


def test_exactly_five_types():
    assert set(ACCOUNT_TYPES) == {"asset", "liability", "equity", "income", "expense"}


def test_unknown_type_rejected_in_python(conn):
    with pytest.raises(InvalidAccountError, match="unknown account type"):
        create_account(conn, "Salary", "revenue")


def test_unknown_type_rejected_by_database(conn):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("INSERT INTO accounts (name, type) VALUES ('Salary', 'revenue')")


def test_duplicate_name_rejected(conn):
    create_account(conn, "Checking", "asset")
    with pytest.raises(InvalidAccountError, match="already exists"):
        create_account(conn, "Checking", "asset")


def test_duplicate_name_rejected_by_database(conn):
    create_account(conn, "Checking", "asset")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute("INSERT INTO accounts (name, type) VALUES ('Checking', 'asset')")


def test_name_is_trimmed_and_duplicate_check_uses_trimmed_name(conn):
    account_id = create_account(conn, "  Checking  ", "asset")
    assert get_account(conn, account_id).name == "Checking"
    with pytest.raises(InvalidAccountError):
        create_account(conn, "Checking", "asset")


@pytest.mark.parametrize("name", ["", "   ", None])
def test_empty_name_rejected(conn, name):
    with pytest.raises(InvalidAccountError, match="empty"):
        create_account(conn, name, "asset")


def test_get_missing_account(conn):
    with pytest.raises(AccountNotFoundError):
        get_account(conn, 999)


def test_list_accounts_sorted_and_filtered(conn):
    create_account(conn, "Salary", "income")
    create_account(conn, "Checking", "asset")
    create_account(conn, "Cash", "asset")
    assert [a.name for a in list_accounts(conn)] == ["Cash", "Checking", "Salary"]
    assert [a.name for a in list_accounts(conn, "asset")] == ["Cash", "Checking"]
    assert list_accounts(conn, "expense") == []


def test_list_accounts_rejects_unknown_type(conn):
    with pytest.raises(InvalidAccountError):
        list_accounts(conn, "revenue")


def test_get_account_by_name(conn):
    account_id = create_account(conn, "Groceries", "expense")
    assert get_account_by_name(conn, "Groceries") == Account(account_id, "Groceries", "expense")
    assert get_account_by_name(conn, "  Groceries ").id == account_id


def test_get_account_by_name_ignores_case(conn):
    account_id = create_account(conn, "Groceries", "expense")
    assert get_account_by_name(conn, "groceries").id == account_id
    assert get_account_by_name(conn, "groceries").name == "Groceries"  # stored spelling kept


def test_get_account_by_name_missing(conn):
    with pytest.raises(AccountNotFoundError, match="no account named"):
        get_account_by_name(conn, "Nope")


def test_names_differing_only_in_case_are_duplicates(conn):
    create_account(conn, "Checking", "asset")
    with pytest.raises(InvalidAccountError, match="already exists"):
        create_account(conn, "CHECKING", "asset")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute("INSERT INTO accounts (name, type) VALUES ('checking', 'asset')")


def test_empty_name_rejected_by_database(conn):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("INSERT INTO accounts (name, type) VALUES ('   ', 'asset')")
