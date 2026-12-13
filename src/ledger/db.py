"""SQLite connection, schema setup and transactions."""

import sqlite3
from contextlib import contextmanager
from importlib import resources
from typing import Iterator

# Shared by the CLI and the web UI, so both use the same ledger by default.
DEFAULT_DB = "ledger.sqlite3"


def connect(path: str = ":memory:") -> sqlite3.Connection:
    """Open a connection with the settings the ledger relies on.

    - Autocommit mode (isolation_level=None): transactions are explicit,
      via transaction().
    - Foreign keys on: SQLite leaves them off unless asked, per connection.
    - Rows come back as sqlite3.Row, so columns can be read by name.
    """
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create all tables, indexes and triggers. Safe to run more than once."""
    sql = resources.files("ledger").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block in one transaction: commit on success, roll back on error.

    Nested use joins the outer transaction, so library functions can call
    each other and still be atomic as a whole.
    """
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
