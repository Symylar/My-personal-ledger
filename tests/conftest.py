import pytest

from ledger.db import connect, init_schema


@pytest.fixture
def conn():
    """A fresh in-memory ledger database for each test."""
    c = connect(":memory:")
    init_schema(c)
    yield c
    c.close()


@pytest.fixture
def acct(conn):
    """A few accounts, returned as a name -> id dict."""
    from ledger.accounts import create_account

    return {
        name: create_account(conn, name, type_)
        for name, type_ in [
            ("Checking", "asset"),
            ("Credit Card", "liability"),
            ("Opening Balance", "equity"),
            ("Salary", "income"),
            ("Groceries", "expense"),
            ("Rent", "expense"),
        ]
    }
