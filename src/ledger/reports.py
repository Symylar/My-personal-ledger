"""Balances and the trial balance. Only posted entries count; drafts never do."""

import sqlite3
from dataclasses import dataclass
from datetime import date

from ledger.accounts import ACCOUNT_TYPES, DEBIT_NORMAL_TYPES, get_account
from ledger.entries import iso_date

_TYPE_ORDER = "CASE a.type " + " ".join(
    f"WHEN '{t}' THEN {i}" for i, t in enumerate(ACCOUNT_TYPES)
) + " END"

# Posted debit/credit totals per account, up to an optional as-of date.
# Accounts without posted lines appear with zero totals.
_TOTALS_SQL = f"""
SELECT a.id, a.name, a.type,
       COALESCE(t.debit, 0) AS debit, COALESCE(t.credit, 0) AS credit
FROM accounts a
LEFT JOIN (
    SELECT l.account_id, SUM(l.debit) AS debit, SUM(l.credit) AS credit
    FROM journal_lines l
    JOIN journal_entries e ON e.id = l.entry_id
    WHERE e.status = 'posted' AND (:as_of IS NULL OR e.entry_date <= :as_of)
    GROUP BY l.account_id
) t ON t.account_id = a.id
WHERE (:account_id IS NULL OR a.id = :account_id)
ORDER BY {_TYPE_ORDER}, a.name
"""


def normal_balance(type_: str, debit: int, credit: int) -> int:
    """Balance on the account's normal side: positive means 'as expected'."""
    return debit - credit if type_ in DEBIT_NORMAL_TYPES else credit - debit


def _totals(conn, as_of, account_id=None):
    params = {"as_of": None if as_of is None else iso_date(as_of), "account_id": account_id}
    return conn.execute(_TOTALS_SQL, params).fetchall()


def account_balance(
    conn: sqlite3.Connection, account_id: int, as_of: date | str | None = None
) -> int:
    """Balance of one account on its normal side, from posted entries up to as_of."""
    account = get_account(conn, account_id)  # raises AccountNotFoundError
    (row,) = _totals(conn, as_of, account_id)
    return normal_balance(account.type, row["debit"], row["credit"])


@dataclass(frozen=True)
class TrialBalanceRow:
    account_id: int
    name: str
    type: str
    debit: int  # net debit balance, or 0
    credit: int  # net credit balance, or 0


@dataclass(frozen=True)
class TrialBalance:
    as_of: str | None
    rows: tuple[TrialBalanceRow, ...]
    total_debit: int
    total_credit: int

    @property
    def is_balanced(self) -> bool:
        return self.total_debit == self.total_credit


def trial_balance(conn: sqlite3.Connection, as_of: date | str | None = None) -> TrialBalance:
    """Every account's net balance in a debit or credit column, with column totals.

    Includes accounts with a zero balance (both columns 0); displays may hide them.
    """
    rows = []
    for r in _totals(conn, as_of):
        net = r["debit"] - r["credit"]
        rows.append(
            TrialBalanceRow(r["id"], r["name"], r["type"], max(net, 0), max(-net, 0))
        )
    return TrialBalance(
        as_of=None if as_of is None else iso_date(as_of),
        rows=tuple(rows),
        total_debit=sum(r.debit for r in rows),
        total_credit=sum(r.credit for r in rows),
    )


@dataclass(frozen=True)
class AccountBalance:
    account_id: int
    name: str
    type: str
    debit: int  # total posted debits
    credit: int  # total posted credits
    balance: int  # on the account's normal side


def balances_by_account(
    conn: sqlite3.Connection, as_of: date | str | None = None
) -> list[AccountBalance]:
    """Every account with its posted totals and normal-side balance, in one query."""
    return [
        AccountBalance(
            r["id"], r["name"], r["type"], r["debit"], r["credit"],
            normal_balance(r["type"], r["debit"], r["credit"]),
        )
        for r in _totals(conn, as_of)
    ]


def totals_by_type(conn: sqlite3.Connection, as_of: date | str | None = None) -> dict[str, int]:
    """Sum of normal-side balances per account type. Always has all five types."""
    totals = {t: 0 for t in ACCOUNT_TYPES}
    for b in balances_by_account(conn, as_of):
        totals[b.type] += b.balance
    return totals
