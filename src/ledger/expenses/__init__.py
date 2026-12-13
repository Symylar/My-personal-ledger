"""Quick personal expense tracking, built on the ledger (DESIGN.md §9).

Nothing here changes the ledger core or its rules. Expenses are ordinary
posted entries made with entries.record_entry; this package adds keyword
rules, a default paid-from setting, a sentence parser and spending reports.
"""

import sqlite3
from importlib import resources


def init_expense_schema(conn: sqlite3.Connection) -> None:
    """Create the expense tracker's tables and triggers. Safe to run more than once.

    Needs the ledger schema first (it references accounts).
    """
    sql = resources.files("ledger.expenses").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)
