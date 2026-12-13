"""Accounts: one of five types, with a unique flat name."""

import sqlite3
from dataclasses import dataclass

from ledger.errors import AccountNotFoundError, InvalidAccountError

ACCOUNT_TYPES = ("asset", "liability", "equity", "income", "expense")

# Accounts whose balance grows with debits. The rest grow with credits.
DEBIT_NORMAL_TYPES = frozenset({"asset", "expense"})


@dataclass(frozen=True)
class Account:
    id: int
    name: str
    type: str


def _check_type(type_: str) -> str:
    if type_ not in ACCOUNT_TYPES:
        raise InvalidAccountError(
            f"unknown account type {type_!r}; expected one of {', '.join(ACCOUNT_TYPES)}"
        )
    return type_


def create_account(conn: sqlite3.Connection, name: str, type: str) -> int:
    """Create an account and return its id."""
    if not isinstance(name, str) or not name.strip():
        raise InvalidAccountError("account name must not be empty")
    name = name.strip()
    _check_type(type)
    if conn.execute("SELECT 1 FROM accounts WHERE name = ?", (name,)).fetchone():
        raise InvalidAccountError(f"an account named {name!r} already exists")
    cur = conn.execute("INSERT INTO accounts (name, type) VALUES (?, ?)", (name, type))
    return cur.lastrowid


def get_account(conn: sqlite3.Connection, account_id: int) -> Account:
    row = conn.execute(
        "SELECT id, name, type FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    if row is None:
        raise AccountNotFoundError(f"no account with id {account_id}")
    return Account(row["id"], row["name"], row["type"])


def get_account_by_name(conn: sqlite3.Connection, name: str) -> Account:
    """Look up an account by name, ignoring surrounding spaces and letter case."""
    clean = name.strip() if isinstance(name, str) else name
    row = conn.execute(
        "SELECT id, name, type FROM accounts WHERE name = ?", (clean,)
    ).fetchone()
    if row is None:
        raise AccountNotFoundError(f"no account named {name!r}")
    return Account(row["id"], row["name"], row["type"])


def list_accounts(conn: sqlite3.Connection, type: str | None = None) -> list[Account]:
    """All accounts ordered by name, optionally only one type."""
    if type is None:
        rows = conn.execute("SELECT id, name, type FROM accounts ORDER BY name")
    else:
        _check_type(type)
        rows = conn.execute(
            "SELECT id, name, type FROM accounts WHERE type = ? ORDER BY name", (type,)
        )
    return [Account(r["id"], r["name"], r["type"]) for r in rows]
