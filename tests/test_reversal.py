import sqlite3
from datetime import date

import pytest

import ledger.entries
from ledger.entries import Line, create_draft, get_entry, record_entry, reverse_entry
from ledger.errors import (
    AlreadyReversedError,
    EntryNotFoundError,
    EntryNotPostedError,
    InvalidEntryError,
)

REVERSAL_DAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    """Pin 'today' so the reversal date is predictable."""
    monkeypatch.setattr(ledger.entries, "_today", lambda: REVERSAL_DAY)


@pytest.fixture
def original(conn, acct):
    return record_entry(
        conn, "2026-01-05", "Groceries at market",
        [Line(acct["Groceries"], debit=4520), Line(acct["Checking"], credit=4520)],
    )


def _net(conn, account_id):
    row = conn.execute(
        "SELECT COALESCE(SUM(l.debit - l.credit), 0) FROM journal_lines l "
        "JOIN journal_entries e ON e.id = l.entry_id "
        "WHERE l.account_id = ? AND e.status = 'posted'",
        (account_id,),
    ).fetchone()
    return row[0]


def test_reversal_swaps_every_line_and_is_posted(conn, acct, original):
    rev = get_entry(conn, reverse_entry(conn, original))
    assert rev.is_posted
    assert rev.lines == (
        Line(acct["Groceries"], credit=4520),
        Line(acct["Checking"], debit=4520),
    )


def test_reversal_is_dated_the_day_it_is_made_not_the_original_date(conn, original):
    assert get_entry(conn, original).entry_date == "2026-01-05"
    rev = get_entry(conn, reverse_entry(conn, original))
    assert rev.entry_date == "2026-12-13"
    assert rev.entry_date != get_entry(conn, original).entry_date


def test_reversal_date_follows_the_real_clock(conn, acct, monkeypatch):
    # Without pinning: the reversal date is whatever today is when it runs.
    monkeypatch.undo()
    entry_id = record_entry(
        conn, "2020-02-02", "Old",
        [Line(acct["Rent"], debit=100), Line(acct["Checking"], credit=100)],
    )
    before = date.today()
    rev_date = get_entry(conn, reverse_entry(conn, entry_id)).entry_date
    assert rev_date in {before.isoformat(), date.today().isoformat()}  # midnight-safe


def test_reversal_links_both_ways(conn, original):
    rev_id = reverse_entry(conn, original)
    assert get_entry(conn, rev_id).reverses_entry_id == original
    assert get_entry(conn, original).reversed_by_entry_id == rev_id


def test_reversal_default_and_custom_description(conn, acct, original):
    rev = get_entry(conn, reverse_entry(conn, original))
    assert rev.description == f"Reversal of #{original}: Groceries at market"
    other = record_entry(
        conn, "2026-02-01", "Rent",
        [Line(acct["Rent"], debit=100), Line(acct["Checking"], credit=100)],
    )
    assert get_entry(conn, reverse_entry(conn, other, "Wrong month")).description == "Wrong month"


def test_reversal_brings_accounts_back_to_zero(conn, acct, original):
    assert _net(conn, acct["Groceries"]) == 4520
    reverse_entry(conn, original)
    assert _net(conn, acct["Groceries"]) == 0
    assert _net(conn, acct["Checking"]) == 0


def test_reversing_a_split_entry(conn, acct):
    entry_id = record_entry(
        conn, "2026-03-01", "Split",
        [
            Line(acct["Rent"], debit=145000),
            Line(acct["Groceries"], debit=3875),
            Line(acct["Credit Card"], credit=148875),
        ],
    )
    reverse_entry(conn, entry_id)
    for name in ("Rent", "Groceries", "Credit Card"):
        assert _net(conn, acct[name]) == 0


def test_an_entry_can_be_reversed_only_once(conn, original):
    rev_id = reverse_entry(conn, original)
    with pytest.raises(AlreadyReversedError, match=f"#{rev_id}"):
        reverse_entry(conn, original)


def test_database_allows_only_one_reversal_per_entry(conn, acct, original):
    reverse_entry(conn, original)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute(
            "INSERT INTO journal_entries (entry_date, description, reverses_entry_id) "
            "VALUES ('2026-12-13', 'second', ?)",
            (original,),
        )


def test_a_draft_cannot_be_reversed(conn, acct):
    draft = create_draft(
        conn, "2026-12-12", "Draft",
        [Line(acct["Rent"], debit=100), Line(acct["Checking"], credit=100)],
    )
    with pytest.raises(EntryNotPostedError, match="draft"):
        reverse_entry(conn, draft)
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 1


def test_reverse_missing_entry(conn):
    with pytest.raises(EntryNotFoundError):
        reverse_entry(conn, 42)


def test_blank_description_rejected_and_nothing_saved(conn, original):
    with pytest.raises(InvalidEntryError, match="description"):
        reverse_entry(conn, original, "   ")
    assert get_entry(conn, original).reversed_by_entry_id is None


def test_a_reversal_can_itself_be_reversed(conn, acct, original):
    rev_id = reverse_entry(conn, original)
    rerev = get_entry(conn, reverse_entry(conn, rev_id))
    assert rerev.lines == get_entry(conn, original).lines
    assert _net(conn, acct["Groceries"]) == 4520


def test_reverse_entry_has_no_date_parameter():
    import inspect

    assert "date" not in inspect.signature(reverse_entry).parameters
    assert "entry_date" not in inspect.signature(reverse_entry).parameters
