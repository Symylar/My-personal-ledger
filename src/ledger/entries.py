"""Journal entries: a header (date, description) and lines.

Lifecycle: draft -> posted. Drafts can be edited or deleted; posted
entries are frozen and corrected only by a reversing entry.
"""

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Sequence

from ledger.db import transaction
from ledger.errors import (
    AccountNotFoundError,
    AlreadyReversedError,
    EntryNotFoundError,
    EntryNotPostedError,
    InvalidEntryError,
    PostedEntryImmutableError,
    UnbalancedEntryError,
)
from ledger.money import is_int_amount, require_int_amount

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _today() -> date:
    """Today's local date. The single place the library asks for it, so tests can pin it."""
    return date.today()


def iso_date(value: date | str) -> str:
    """Normalise a date or 'YYYY-MM-DD' text to 'YYYY-MM-DD'; reject anything else."""
    if isinstance(value, datetime):
        raise InvalidEntryError("expected a date, not a datetime")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and _ISO_DATE_RE.fullmatch(value.strip()):
        try:
            return date.fromisoformat(value.strip()).isoformat()
        except ValueError:
            pass
    raise InvalidEntryError(f"{value!r} is not a valid date (use YYYY-MM-DD)")


def _clean_description(description: str) -> str:
    if not isinstance(description, str) or not description.strip():
        raise InvalidEntryError("description must not be empty")
    return description.strip()


@dataclass(frozen=True)
class Line:
    """One side of an entry: an account and exactly one positive amount."""

    account_id: int
    debit: int = 0
    credit: int = 0

    def __post_init__(self) -> None:
        if not is_int_amount(self.account_id):
            raise InvalidEntryError(f"account_id must be an integer, got {self.account_id!r}")
        require_int_amount(self.debit, "debit")
        require_int_amount(self.credit, "credit")
        if self.debit < 0 or self.credit < 0:
            raise InvalidEntryError("amounts must not be negative")
        if (self.debit > 0) == (self.credit > 0):
            raise InvalidEntryError("a line needs exactly one of debit or credit")


@dataclass(frozen=True)
class Entry:
    id: int
    entry_date: str
    description: str
    status: str
    posted_at: str | None
    reverses_entry_id: int | None
    reversed_by_entry_id: int | None
    lines: tuple[Line, ...]

    @property
    def is_posted(self) -> bool:
        return self.status == "posted"

    @property
    def total_debit(self) -> int:
        return sum(line.debit for line in self.lines)

    @property
    def total_credit(self) -> int:
        return sum(line.credit for line in self.lines)


def _check_lines(lines: Iterable[Line]) -> tuple[Line, ...]:
    lines = tuple(lines)
    for line in lines:
        if not isinstance(line, Line):
            raise InvalidEntryError(f"expected Line objects, got {type(line).__name__}")
    return lines


def validate_lines(lines: Iterable[Line]) -> None:
    """Check lines are postable: at least two, and total debits equal total credits.

    Pure: no database access. Each Line already guarantees one positive integer side.
    """
    lines = _check_lines(lines)
    if len(lines) < 2:
        raise InvalidEntryError(f"an entry needs at least two lines to be posted, got {len(lines)}")
    debits = sum(line.debit for line in lines)
    credits = sum(line.credit for line in lines)
    if debits != credits:
        raise UnbalancedEntryError(debits, credits)


def _check_accounts_exist(conn: sqlite3.Connection, lines: Sequence[Line]) -> None:
    for account_id in {line.account_id for line in lines}:
        if not conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone():
            raise AccountNotFoundError(f"no account with id {account_id}")


def _insert_lines(conn: sqlite3.Connection, entry_id: int, lines: Sequence[Line]) -> None:
    conn.executemany(
        "INSERT INTO journal_lines (entry_id, account_id, debit, credit) VALUES (?, ?, ?, ?)",
        [(entry_id, l.account_id, l.debit, l.credit) for l in lines],
    )


def _insert_draft(
    conn: sqlite3.Connection,
    entry_date: date | str,
    description: str,
    lines: Iterable[Line],
    reverses_entry_id: int | None = None,
) -> int:
    entry_date = iso_date(entry_date)
    description = _clean_description(description)
    lines = _check_lines(lines)
    with transaction(conn):
        _check_accounts_exist(conn, lines)
        cur = conn.execute(
            "INSERT INTO journal_entries (entry_date, description, reverses_entry_id) "
            "VALUES (?, ?, ?)",
            (entry_date, description, reverses_entry_id),
        )
        _insert_lines(conn, cur.lastrowid, lines)
        return cur.lastrowid


def create_draft(
    conn: sqlite3.Connection,
    entry_date: date | str,
    description: str,
    lines: Iterable[Line] = (),
) -> int:
    """Save a draft entry. Drafts may be incomplete or unbalanced; posting checks."""
    return _insert_draft(conn, entry_date, description, lines)


def _status(conn: sqlite3.Connection, entry_id: int) -> str:
    row = conn.execute("SELECT status FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        raise EntryNotFoundError(f"no journal entry with id {entry_id}")
    return row["status"]


def delete_draft(conn: sqlite3.Connection, entry_id: int) -> None:
    """Delete a draft and its lines. Posted entries cannot be deleted."""
    with transaction(conn):
        if _status(conn, entry_id) == "posted":
            raise PostedEntryImmutableError(
                f"entry #{entry_id} is posted and cannot be deleted; reverse it instead"
            )
        conn.execute("DELETE FROM journal_entries WHERE id = ?", (entry_id,))


def get_entry(conn: sqlite3.Connection, entry_id: int) -> Entry:
    row = conn.execute(
        "SELECT e.*, r.id AS reversed_by_entry_id FROM journal_entries e "
        "LEFT JOIN journal_entries r ON r.reverses_entry_id = e.id WHERE e.id = ?",
        (entry_id,),
    ).fetchone()
    if row is None:
        raise EntryNotFoundError(f"no journal entry with id {entry_id}")
    lines = tuple(
        Line(r["account_id"], r["debit"], r["credit"])
        for r in conn.execute(
            "SELECT account_id, debit, credit FROM journal_lines WHERE entry_id = ? ORDER BY id",
            (entry_id,),
        )
    )
    return Entry(
        id=row["id"],
        entry_date=row["entry_date"],
        description=row["description"],
        status=row["status"],
        posted_at=row["posted_at"],
        reverses_entry_id=row["reverses_entry_id"],
        reversed_by_entry_id=row["reversed_by_entry_id"],
        lines=lines,
    )


def post_entry(conn: sqlite3.Connection, entry_id: int) -> None:
    """Post a draft. After this the entry can never change."""
    with transaction(conn):
        entry = get_entry(conn, entry_id)
        if entry.is_posted:
            raise PostedEntryImmutableError(f"entry #{entry_id} is already posted")
        validate_lines(entry.lines)
        conn.execute(
            "UPDATE journal_entries SET status = 'posted', "
            "posted_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?",
            (entry_id,),
        )


def record_entry(
    conn: sqlite3.Connection,
    entry_date: date | str,
    description: str,
    lines: Iterable[Line],
) -> int:
    """Create and post an entry in one step (all or nothing). Returns its id."""
    lines = _check_lines(lines)
    validate_lines(lines)
    with transaction(conn):
        entry_id = create_draft(conn, entry_date, description, lines)
        post_entry(conn, entry_id)
    return entry_id


def reverse_entry(
    conn: sqlite3.Connection, entry_id: int, description: str | None = None
) -> int:
    """Correct a posted entry by posting its mirror image. Returns the new entry's id.

    The reversal is always dated today, the day it is made, never the original
    entry's date. Every line is copied with debit and credit swapped.
    """
    with transaction(conn):
        original = get_entry(conn, entry_id)
        if not original.is_posted:
            raise EntryNotPostedError(
                f"entry #{entry_id} is a draft; edit or delete it instead of reversing"
            )
        if original.reversed_by_entry_id is not None:
            raise AlreadyReversedError(
                f"entry #{entry_id} was already reversed by #{original.reversed_by_entry_id}"
            )
        if description is None:
            description = f"Reversal of #{entry_id}: {original.description}"
        swapped = [Line(l.account_id, debit=l.credit, credit=l.debit) for l in original.lines]
        new_id = _insert_draft(conn, _today(), description, swapped, reverses_entry_id=entry_id)
        post_entry(conn, new_id)
    return new_id


def update_draft(
    conn: sqlite3.Connection,
    entry_id: int,
    entry_date: date | str,
    description: str,
    lines: Iterable[Line],
) -> None:
    """Replace a draft's header and all of its lines in one step. Drafts only."""
    entry_date = iso_date(entry_date)
    description = _clean_description(description)
    lines = _check_lines(lines)
    with transaction(conn):
        if _status(conn, entry_id) == "posted":
            raise PostedEntryImmutableError(
                f"entry #{entry_id} is posted and cannot be edited; reverse it instead"
            )
        _check_accounts_exist(conn, lines)
        conn.execute(
            "UPDATE journal_entries SET entry_date = ?, description = ? WHERE id = ?",
            (entry_date, description, entry_id),
        )
        conn.execute("DELETE FROM journal_lines WHERE entry_id = ?", (entry_id,))
        _insert_lines(conn, entry_id, lines)


@dataclass(frozen=True)
class EntrySummary:
    """One row of a journal listing."""

    id: int
    entry_date: str
    description: str
    status: str
    total_debit: int
    reverses_entry_id: int | None
    reversed_by_entry_id: int | None


ENTRY_STATUSES = ("draft", "posted")

_LIST_SQL = """
SELECT e.id, e.entry_date, e.description, e.status, e.reverses_entry_id,
       r.id AS reversed_by_entry_id,
       (SELECT COALESCE(SUM(debit), 0) FROM journal_lines WHERE entry_id = e.id) AS total_debit
FROM journal_entries e
LEFT JOIN journal_entries r ON r.reverses_entry_id = e.id
WHERE (:status IS NULL OR e.status = :status)
  AND (:account_id IS NULL OR EXISTS (
        SELECT 1 FROM journal_lines WHERE entry_id = e.id AND account_id = :account_id))
ORDER BY e.entry_date DESC, e.id DESC
LIMIT :limit
"""


def list_entries(
    conn: sqlite3.Connection,
    status: str | None = None,
    account_id: int | None = None,
    limit: int | None = None,
) -> list[EntrySummary]:
    """Entries newest first (by date, then id), optionally filtered."""
    if status is not None and status not in ENTRY_STATUSES:
        raise InvalidEntryError(f"unknown status {status!r}; expected draft or posted")
    if limit is not None and (not is_int_amount(limit) or limit < 1):
        raise InvalidEntryError(f"limit must be a positive integer, got {limit!r}")
    rows = conn.execute(
        _LIST_SQL,
        {"status": status, "account_id": account_id, "limit": -1 if limit is None else limit},
    )
    return [
        EntrySummary(
            r["id"], r["entry_date"], r["description"], r["status"],
            r["total_debit"], r["reverses_entry_id"], r["reversed_by_entry_id"],
        )
        for r in rows
    ]


def count_drafts(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM journal_entries WHERE status = 'draft'"
    ).fetchone()[0]
