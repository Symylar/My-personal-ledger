"""Users who may sign in to the web app (DESIGN.md §11).

Nothing here changes the ledger core. Only salted password hashes are
stored; the plain password is never kept, logged or printed.
"""

import sqlite3
from importlib import resources


def init_auth_schema(conn: sqlite3.Connection) -> None:
    """Create the users table. Safe to run more than once."""
    sql = resources.files("ledger.auth").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)
