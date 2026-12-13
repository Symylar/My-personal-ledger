"""The balance sheet, built on reports.balances_by_account (DESIGN.md §12).

Read-only: nothing is posted. Income and expenses are never closed into
equity; instead "Earnings to date" (all posted income minus all posted
expenses up to the as-of date) is computed and shown under Equity, so
assets = liabilities + equity holds without a closing entry.
"""

import sqlite3
from dataclasses import dataclass
from datetime import date

from ledger import entries
from ledger.entries import iso_date
from ledger.reports import AccountBalance, balances_by_account


@dataclass(frozen=True)
class BalanceSheet:
    as_of: str
    assets: tuple[AccountBalance, ...]
    liabilities: tuple[AccountBalance, ...]
    equity: tuple[AccountBalance, ...]  # equity accounts only; earnings are separate
    total_assets: int
    total_liabilities: int
    earnings_to_date: int  # posted income − posted expenses, up to as_of
    total_equity: int  # equity accounts + earnings to date

    @property
    def net_worth(self) -> int:
        return self.total_assets - self.total_liabilities

    @property
    def liabilities_and_equity(self) -> int:
        return self.total_liabilities + self.total_equity

    @property
    def difference(self) -> int:
        """Assets − (liabilities + equity). Always 0 for a ledger whose entries balance."""
        return self.total_assets - self.liabilities_and_equity

    @property
    def is_balanced(self) -> bool:
        return self.difference == 0


def balance_sheet(conn: sqlite3.Connection, as_of: date | str | None = None) -> BalanceSheet:
    """Assets, liabilities and equity from posted entries up to as_of (default: today)."""
    as_of = iso_date(entries._today() if as_of is None else as_of)  # bad dates raise
    by_type: dict[str, list[AccountBalance]] = {t: [] for t in ("asset", "liability", "equity", "income", "expense")}
    for b in balances_by_account(conn, as_of):
        by_type[b.type].append(b)

    def total(type_: str) -> int:
        return sum(b.balance for b in by_type[type_])

    earnings = total("income") - total("expense")
    return BalanceSheet(
        as_of=as_of,
        assets=tuple(by_type["asset"]),
        liabilities=tuple(by_type["liability"]),
        equity=tuple(by_type["equity"]),
        total_assets=total("asset"),
        total_liabilities=total("liability"),
        earnings_to_date=earnings,
        total_equity=total("equity") + earnings,
    )
