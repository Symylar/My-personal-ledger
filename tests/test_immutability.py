import sqlite3

import pytest

from ledger.entries import Line, create_draft, delete_draft, get_entry, record_entry
from ledger.errors import PostedEntryImmutableError


@pytest.fixture
def posted(conn, acct):
    return record_entry(
        conn, "2026-12-12", "Groceries",
        [Line(acct["Groceries"], debit=5420), Line(acct["Checking"], credit=5420)],
    )


@pytest.fixture
def draft(conn, acct):
    return create_draft(
        conn, "2026-12-12", "Draft",
        [Line(acct["Groceries"], debit=100), Line(acct["Checking"], credit=100)],
    )


def _snapshot(conn):
    return (
        [tuple(r) for r in conn.execute("SELECT * FROM journal_entries ORDER BY id")],
        [tuple(r) for r in conn.execute("SELECT * FROM journal_lines ORDER BY id")],
    )


# --- Through the library -------------------------------------------------

def test_library_refuses_to_delete_posted_entry(conn, posted):
    before = _snapshot(conn)
    with pytest.raises(PostedEntryImmutableError, match="reverse it instead"):
        delete_draft(conn, posted)
    assert _snapshot(conn) == before


# --- Through raw SQL: the database backstop -------------------------------

@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE journal_entries SET description = 'edited' WHERE id = :id",
        "UPDATE journal_entries SET entry_date = '2020-01-01' WHERE id = :id",
        "UPDATE journal_entries SET status = 'draft', posted_at = NULL WHERE id = :id",
    ],
    ids=["description", "date", "un-post"],
)
def test_posted_entry_header_cannot_be_updated(conn, posted, sql):
    before = _snapshot(conn)
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        conn.execute(sql, {"id": posted})
    assert _snapshot(conn) == before


def test_posted_entry_cannot_be_deleted(conn, posted):
    before = _snapshot(conn)
    with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
        conn.execute("DELETE FROM journal_entries WHERE id = ?", (posted,))
    assert _snapshot(conn) == before


def test_posted_line_cannot_be_updated(conn, posted):
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        conn.execute("UPDATE journal_lines SET debit = 1 WHERE entry_id = ? AND debit > 0", (posted,))


def test_posted_line_cannot_be_deleted(conn, posted):
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        conn.execute("DELETE FROM journal_lines WHERE entry_id = ?", (posted,))


def test_line_cannot_be_added_to_posted_entry(conn, acct, posted):
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        conn.execute(
            "INSERT INTO journal_lines (entry_id, account_id, debit) VALUES (?, ?, 100)",
            (posted, acct["Rent"]),
        )


def test_draft_line_cannot_be_moved_into_posted_entry(conn, posted, draft):
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        conn.execute("UPDATE journal_lines SET entry_id = ? WHERE entry_id = ?", (posted, draft))


def test_posted_line_cannot_be_moved_out(conn, posted, draft):
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        conn.execute("UPDATE journal_lines SET entry_id = ? WHERE entry_id = ?", (draft, posted))


# --- Drafts stay editable ---------------------------------------------------

def test_draft_header_and_lines_can_be_edited(conn, acct, draft):
    conn.execute("UPDATE journal_entries SET description = 'Edited' WHERE id = ?", (draft,))
    conn.execute("UPDATE journal_lines SET debit = 200 WHERE entry_id = ? AND debit > 0", (draft,))
    conn.execute("UPDATE journal_lines SET credit = 200 WHERE entry_id = ? AND credit > 0", (draft,))
    conn.execute(
        "INSERT INTO journal_lines (entry_id, account_id, debit) VALUES (?, ?, 50)",
        (draft, acct["Rent"]),
    )
    entry = get_entry(conn, draft)
    assert entry.description == "Edited"
    assert entry.total_debit == 250 and entry.total_credit == 200


def test_draft_can_be_deleted_next_to_posted_entries(conn, posted, draft):
    delete_draft(conn, draft)
    assert get_entry(conn, posted).is_posted
