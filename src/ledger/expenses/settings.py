"""Quick-add settings: the default "paid from" account for expenses, and the
default "received into" account for income (DESIGN.md §9.5, §10.4)."""

import sqlite3

from ledger.accounts import Account, get_account, get_account_by_name, list_accounts
from ledger.db import transaction
from ledger.errors import AccountNotFoundError
from ledger.expenses.errors import InvalidSettingError

PAID_FROM_TYPES = ("asset", "liability")  # money leaves a bank, cash or a card
RECEIVED_INTO_TYPES = ("asset",)  # income lands in a bank, cash, savings or a gift card


def paid_from_accounts(conn: sqlite3.Connection) -> list[Account]:
    """Accounts an expense can be paid from: assets, then liabilities, by name."""
    return [a for t in PAID_FROM_TYPES for a in list_accounts(conn, type=t)]


def get_default_paid_from(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT default_paid_from_id FROM expense_settings WHERE id = 1").fetchone()
    return None if row is None else row["default_paid_from_id"]


def set_default_paid_from(conn: sqlite3.Connection, account_id: int | None) -> None:
    """Choose the default paid-from account (an asset or liability), or None for none."""
    with transaction(conn):
        if account_id is not None:
            account = get_account(conn, account_id)  # AccountNotFoundError if missing
            if account.type not in PAID_FROM_TYPES:
                raise InvalidSettingError(
                    f"{account.name} is an {account.type} account; "
                    "expenses are paid from an asset or liability account"
                )
        conn.execute(
            "INSERT INTO expense_settings (id, default_paid_from_id) VALUES (1, ?) "
            "ON CONFLICT (id) DO UPDATE SET default_paid_from_id = excluded.default_paid_from_id",
            (account_id,),
        )


def seed_default_paid_from(conn: sqlite3.Connection, name: str = "Checking") -> bool:
    """Set the default to the starter Checking account if nothing is set yet. True if set."""
    with transaction(conn):
        if get_default_paid_from(conn) is not None:
            return False
        try:
            account = get_account_by_name(conn, name)
        except AccountNotFoundError:
            return False
        if account.type not in PAID_FROM_TYPES:
            return False
        set_default_paid_from(conn, account.id)
        return True


# --- received into (income) ------------------------------------------------------------

def received_into_accounts(conn: sqlite3.Connection) -> list[Account]:
    """Accounts income can be received into: asset accounts, by name."""
    return [a for t in RECEIVED_INTO_TYPES for a in list_accounts(conn, type=t)]


def get_default_received_into(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT default_received_into_id FROM income_settings WHERE id = 1").fetchone()
    return None if row is None else row["default_received_into_id"]


def set_default_received_into(conn: sqlite3.Connection, account_id: int | None) -> None:
    """Choose the default received-into account (an asset), or None for none."""
    with transaction(conn):
        if account_id is not None:
            account = get_account(conn, account_id)  # AccountNotFoundError if missing
            if account.type not in RECEIVED_INTO_TYPES:
                article = "an" if account.type[0] in "aeiou" else "a"
                raise InvalidSettingError(
                    f"{account.name} is {article} {account.type} account; "
                    "income is received into an asset account"
                )
        conn.execute(
            "INSERT INTO income_settings (id, default_received_into_id) VALUES (1, ?) "
            "ON CONFLICT (id) DO UPDATE SET default_received_into_id = excluded.default_received_into_id",
            (account_id,),
        )


def effective_received_into(conn: sqlite3.Connection) -> int | None:
    """The account quick add puts income into when the sentence names none.

    The received-into setting if there is one; otherwise the paid-from default,
    when that is an asset account (a bank or cash account works both ways). A
    credit card (liability) can't receive income, so it is never used here.
    """
    chosen = get_default_received_into(conn)
    if chosen is not None:
        return chosen
    paid_from = get_default_paid_from(conn)
    if paid_from is not None and get_account(conn, paid_from).type in RECEIVED_INTO_TYPES:
        return paid_from
    return None


def seed_default_received_into(conn: sqlite3.Connection, name: str = "Checking") -> bool:
    """Set the default to the starter Checking account if nothing is set yet. True if set."""
    with transaction(conn):
        if get_default_received_into(conn) is not None:
            return False
        try:
            account = get_account_by_name(conn, name)
        except AccountNotFoundError:
            return False
        if account.type not in RECEIVED_INTO_TYPES:
            return False
        set_default_received_into(conn, account.id)
        return True
