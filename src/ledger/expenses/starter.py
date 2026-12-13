"""Starter accounts the tracker adds beside the core's starter chart (DESIGN.md §10.2).

The core's seed.STARTER_ACCOUNTS is left untouched; these are created with the
core's create_account, following the same rule (D3): idempotent, and names that
already exist (whatever their type) are left alone.
"""

import sqlite3

from ledger.accounts import create_account
from ledger.db import transaction

TRACKER_ACCOUNTS: tuple[tuple[str, str], ...] = (
    ("Gifts Received", "income"),
    ("Gift Card", "asset"),
)


def seed_tracker_accounts(conn: sqlite3.Connection) -> list[str]:
    """Create any tracker starter accounts that are missing. Returns the names created."""
    created = []
    with transaction(conn):
        for name, type_ in TRACKER_ACCOUNTS:
            if conn.execute("SELECT 1 FROM accounts WHERE name = ?", (name,)).fetchone():
                continue
            create_account(conn, name, type_)
            created.append(name)
    return created
