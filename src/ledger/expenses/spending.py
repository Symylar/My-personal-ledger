"""Spending reports: per expense account per month, from posted entries only.

Spend for an expense account is the sum of (debit - credit) on posted lines,
so refunds and reversals (credits to the expense account) reduce it. A
reversal counts in the month it is dated, which is the day it was made.
"""

import re
import sqlite3
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from ledger.accounts import list_accounts
from ledger.expenses.errors import InvalidMonthError

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")

_SPEND_SQL = """
SELECT l.account_id, substr(e.entry_date, 1, 7) AS month,
       SUM(l.debit) - SUM(l.credit) AS net
FROM journal_lines l
JOIN journal_entries e ON e.id = l.entry_id
JOIN accounts a ON a.id = l.account_id
WHERE e.status = 'posted' AND a.type = 'expense'
  AND e.entry_date >= :start AND e.entry_date < :end
GROUP BY l.account_id, month
"""


def parse_month(value: str | date) -> str:
    """'2026-12' (or a date) -> '2026-12'. Raises InvalidMonthError otherwise."""
    if isinstance(value, date):
        return f"{value.year:04d}-{value.month:02d}"
    m = _MONTH_RE.fullmatch(value.strip()) if isinstance(value, str) else None
    if not m or not 1 <= int(m[2]) <= 12 or int(m[1]) < 1:
        raise InvalidMonthError(f"{value!r} is not a valid month (use YYYY-MM)")
    return f"{m[1]}-{m[2]}"


def shift_month(month: str, months: int) -> str:
    """shift_month('2026-01', -1) -> '2025-12'."""
    year, mon = map(int, parse_month(month).split("-"))
    index = year * 12 + (mon - 1) + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_label(month: str) -> str:
    """'2026-12' -> 'December 2026'."""
    year, mon = map(int, parse_month(month).split("-"))
    return date(year, mon, 1).strftime("%B %Y")


def _spend_by_month(conn: sqlite3.Connection, first: str, last: str) -> dict[tuple[int, str], int]:
    """(account_id, 'YYYY-MM') -> net spend, for months first..last inclusive."""
    params = {"start": f"{first}-01", "end": f"{shift_month(last, 1)}-01"}
    return {(r["account_id"], r["month"]): r["net"] for r in conn.execute(_SPEND_SQL, params)}


def percent_change(current: int, previous: int) -> int | None:
    """Whole-number % change, or None when there's nothing to compare with (previous <= 0)."""
    if previous <= 0:
        return None
    return round(Fraction(100 * (current - previous), previous))


@dataclass(frozen=True)
class CategorySpend:
    account_id: int
    name: str
    amount: int
    previous: int

    @property
    def change(self) -> int:
        return self.amount - self.previous

    @property
    def percent(self) -> int | None:
        return percent_change(self.amount, self.previous)


@dataclass(frozen=True)
class MonthlySummary:
    month: str
    previous_month: str
    rows: tuple[CategorySpend, ...]  # accounts with spend this month or last, biggest first
    total: int
    previous_total: int

    @property
    def change(self) -> int:
        return self.total - self.previous_total

    @property
    def percent(self) -> int | None:
        return percent_change(self.total, self.previous_total)


def monthly_summary(conn: sqlite3.Connection, month: str | date) -> MonthlySummary:
    """Spend per expense account for a month, with the previous month for comparison."""
    month = parse_month(month)
    previous = shift_month(month, -1)
    spend = _spend_by_month(conn, previous, month)
    rows = []
    for account in list_accounts(conn, type="expense"):
        now, before = spend.get((account.id, month), 0), spend.get((account.id, previous), 0)
        if now or before:
            rows.append(CategorySpend(account.id, account.name, now, before))
    rows.sort(key=lambda r: (-r.amount, r.name.lower()))
    return MonthlySummary(
        month=month,
        previous_month=previous,
        rows=tuple(rows),
        total=sum(r.amount for r in rows),
        previous_total=sum(r.previous for r in rows),
    )


@dataclass(frozen=True)
class CategoryHistory:
    account_id: int
    name: str
    amounts: tuple[int, ...]  # one per month, oldest first

    @property
    def total(self) -> int:
        return sum(self.amounts)


@dataclass(frozen=True)
class SpendingHistory:
    months: tuple[str, ...]  # oldest first
    totals: tuple[int, ...]  # one per month
    categories: tuple[CategoryHistory, ...]  # accounts with any spend in the period, biggest first

    @property
    def total(self) -> int:
        return sum(self.totals)


def spending_history(conn: sqlite3.Connection, end_month: str | date, months: int = 12) -> SpendingHistory:
    """Total and per-category spend for each of the `months` months ending at end_month."""
    if not isinstance(months, int) or isinstance(months, bool) or months < 1:
        raise InvalidMonthError(f"months must be a positive integer, got {months!r}")
    end_month = parse_month(end_month)
    span = tuple(shift_month(end_month, i - months + 1) for i in range(months))
    spend = _spend_by_month(conn, span[0], span[-1])
    categories = []
    for account in list_accounts(conn, type="expense"):
        amounts = tuple(spend.get((account.id, m), 0) for m in span)
        if any(amounts):
            categories.append(CategoryHistory(account.id, account.name, amounts))
    categories.sort(key=lambda c: (-c.total, c.name.lower()))
    totals = tuple(sum(c.amounts[i] for c in categories) for i in range(months))
    return SpendingHistory(months=span, totals=totals, categories=tuple(categories))
