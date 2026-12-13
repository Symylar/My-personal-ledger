import re
import sqlite3

import pytest

from ledger.entries import Line, create_draft, get_entry, post_entry, record_entry, validate_lines
from ledger.errors import (
    AccountNotFoundError,
    EntryNotFoundError,
    InvalidEntryError,
    PostedEntryImmutableError,
    UnbalancedEntryError,
)


# --- validate_lines (pure) -------------------------------------------------

def test_balanced_two_lines_are_valid():
    validate_lines([Line(1, debit=5420), Line(2, credit=5420)])


def test_balanced_split_is_valid():
    # Paid 100.00: 60.00 groceries + 40.00 household, from checking.
    validate_lines([Line(1, debit=6000), Line(2, debit=4000), Line(3, credit=10000)])


@pytest.mark.parametrize("count", [0, 1])
def test_fewer_than_two_lines_invalid(count):
    with pytest.raises(InvalidEntryError, match="at least two lines"):
        validate_lines([Line(1, debit=100)][:count])


def test_unbalanced_is_invalid_with_a_clear_message():
    with pytest.raises(UnbalancedEntryError) as err:
        validate_lines([Line(1, debit=5000), Line(2, credit=4500)])
    assert err.value.debits == 5000 and err.value.credits == 4500
    assert str(err.value) == "debits 50.00 ≠ credits 45.00 (difference 5.00)"


def test_unbalanced_is_an_invalid_entry_error():
    assert issubclass(UnbalancedEntryError, InvalidEntryError)


# --- post_entry -------------------------------------------------------------

def _draft(conn, acct, debit=5420, credit=5420):
    return create_draft(
        conn,
        "2026-12-12",
        "Groceries",
        [Line(acct["Groceries"], debit=debit), Line(acct["Checking"], credit=credit)],
    )


def test_post_a_balanced_draft(conn, acct):
    entry_id = _draft(conn, acct)
    post_entry(conn, entry_id)
    entry = get_entry(conn, entry_id)
    assert entry.is_posted
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", entry.posted_at)


def test_post_a_three_line_split(conn, acct):
    entry_id = create_draft(
        conn,
        "2026-12-01",
        "Rent and groceries on the card",
        [
            Line(acct["Rent"], debit=145000),
            Line(acct["Groceries"], debit=3875),
            Line(acct["Credit Card"], credit=148875),
        ],
    )
    post_entry(conn, entry_id)
    assert get_entry(conn, entry_id).is_posted


def test_unbalanced_draft_cannot_be_posted(conn, acct):
    entry_id = _draft(conn, acct, debit=5000, credit=4500)
    with pytest.raises(UnbalancedEntryError):
        post_entry(conn, entry_id)
    assert get_entry(conn, entry_id).status == "draft"


def test_one_line_draft_cannot_be_posted(conn, acct):
    entry_id = create_draft(conn, "2026-12-12", "x", [Line(acct["Rent"], debit=100)])
    with pytest.raises(InvalidEntryError, match="at least two lines"):
        post_entry(conn, entry_id)


def test_posting_twice_is_rejected(conn, acct):
    entry_id = _draft(conn, acct)
    post_entry(conn, entry_id)
    with pytest.raises(PostedEntryImmutableError, match="already posted"):
        post_entry(conn, entry_id)


def test_post_missing_entry(conn):
    with pytest.raises(EntryNotFoundError):
        post_entry(conn, 42)


# --- record_entry -------------------------------------------------------------

def test_record_entry_creates_and_posts(conn, acct):
    entry_id = record_entry(
        conn, "2026-12-12", "Groceries",
        [Line(acct["Groceries"], debit=5420), Line(acct["Checking"], credit=5420)],
    )
    assert get_entry(conn, entry_id).is_posted


def test_record_entry_unbalanced_saves_nothing(conn, acct):
    with pytest.raises(UnbalancedEntryError):
        record_entry(
            conn, "2026-12-12", "Oops",
            [Line(acct["Groceries"], debit=5000), Line(acct["Checking"], credit=4500)],
        )
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0


def test_record_entry_failure_after_insert_rolls_back(conn, acct):
    # Balanced but with an unknown account: fails inside the transaction.
    with pytest.raises(AccountNotFoundError):
        record_entry(conn, "2026-12-12", "x", [Line(acct["Rent"], debit=1), Line(999, credit=1)])
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0


# --- The database backstop (raw SQL) -------------------------------------------

def _raw_post(conn, entry_id):
    conn.execute(
        "UPDATE journal_entries SET status = 'posted', posted_at = '2026-12-13T00:00:00Z' "
        "WHERE id = ?",
        (entry_id,),
    )


def test_trigger_blocks_posting_unbalanced_draft(conn, acct):
    entry_id = _draft(conn, acct, debit=5000, credit=4500)
    with pytest.raises(sqlite3.IntegrityError, match="debits must equal"):
        _raw_post(conn, entry_id)
    assert get_entry(conn, entry_id).status == "draft"


def test_trigger_blocks_posting_with_one_line(conn, acct):
    entry_id = create_draft(conn, "2026-12-12", "x", [Line(acct["Rent"], debit=100)])
    with pytest.raises(sqlite3.IntegrityError, match="at least two lines"):
        _raw_post(conn, entry_id)


def test_trigger_allows_posting_balanced_draft(conn, acct):
    entry_id = _draft(conn, acct)
    _raw_post(conn, entry_id)
    assert get_entry(conn, entry_id).is_posted


def test_cannot_insert_an_entry_as_already_posted(conn):
    with pytest.raises(sqlite3.IntegrityError, match="created as drafts"):
        conn.execute(
            "INSERT INTO journal_entries (entry_date, description, status, posted_at) "
            "VALUES ('2026-12-12', 'sneaky', 'posted', '2026-12-12T00:00:00Z')"
        )


def test_posted_needs_posted_at(conn, acct):
    entry_id = _draft(conn, acct)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("UPDATE journal_entries SET status = 'posted' WHERE id = ?", (entry_id,))
