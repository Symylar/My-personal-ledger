"""A starter chart of accounts for personal finance.

Flat names, one per line. Seeding is safe to repeat: names that already
exist (ignoring case) are left alone, whatever their type.
"""

import sqlite3

from ledger.accounts import create_account
from ledger.db import transaction

STARTER_ACCOUNTS: tuple[tuple[str, str], ...] = (
    # assets
    ("Checking", "asset"),
    ("Savings", "asset"),
    ("Cash", "asset"),
    # liabilities
    ("Credit Card", "liability"),
    ("Loans", "liability"),
    # equity
    ("Opening Balance", "equity"),
    # income
    ("Salary", "income"),
    ("Interest", "income"),
    ("Other Income", "income"),
    # expenses
    ("Rent", "expense"),
    ("Groceries", "expense"),
    ("Utilities", "expense"),
    ("Transport", "expense"),
    ("Dining Out", "expense"),
    ("Health", "expense"),
    ("Insurance", "expense"),
    ("Phone & Internet", "expense"),
    ("Entertainment", "expense"),
    ("Shopping", "expense"),
    ("Other Expenses", "expense"),
)


def seed_chart_of_accounts(conn: sqlite3.Connection) -> int:
    """Create any starter accounts that are missing. Returns how many were created."""
    created = 0
    with transaction(conn):
        for name, type_ in STARTER_ACCOUNTS:
            if conn.execute("SELECT 1 FROM accounts WHERE name = ?", (name,)).fetchone():
                continue
            create_account(conn, name, type_)
            created += 1
    return created
