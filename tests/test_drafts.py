import sqlite3
from datetime import date, datetime

import pytest

from ledger.entries import Line, create_draft, delete_draft, get_entry, iso_date
from ledger.errors import (
    AccountNotFoundError,
    EntryNotFoundError,
    InvalidAmountError,
    InvalidEntryError,
)


# --- Line -----------------------------------------------------------------

def test_line_with_debit_or_credit():
    assert Line(1, debit=500).debit == 500
    assert Line(1, credit=500).credit == 500


@pytest.mark.parametrize(
    "kwargs",
    [dict(debit=500, credit=500), dict(), dict(debit=0, credit=0)],
    ids=["both sides", "neither side", "both zero"],
)
def test_line_needs_exactly_one_side(kwargs):
    with pytest.raises(InvalidEntryError, match="exactly one"):
        Line(1, **kwargs)


def test_line_rejects_negative_amounts():
    with pytest.raises(InvalidEntryError, match="negative"):
        Line(1, debit=-500)


@pytest.mark.parametrize("amount", [5.0, 12.34, True, "500", None])
def test_line_rejects_non_integer_amounts(amount):
    with pytest.raises(InvalidAmountError):
        Line(1, debit=amount)


@pytest.mark.parametrize("account_id", ["1", 1.0, True, None])
def test_line_rejects_non_integer_account(account_id):
    with pytest.raises(InvalidEntryError, match="account_id"):
        Line(account_id, debit=100)


# --- Dates ----------------------------------------------------------------

def test_iso_date_accepts_date_and_iso_text():
    assert iso_date(date(2026, 12, 13)) == "2026-12-13"
    assert iso_date("2026-12-13") == "2026-12-13"
    assert iso_date(" 2026-12-13 ") == "2026-12-13"


@pytest.mark.parametrize(
    "value", ["2026-13-01", "2026-02-30", "20261213", "13/12/2026", "2026-1-5", "", None, 20261213]
)
def test_iso_date_rejects_bad_dates(value):
    with pytest.raises(InvalidEntryError, match="date"):
        iso_date(value)


def test_iso_date_rejects_datetime():
    with pytest.raises(InvalidEntryError, match="datetime"):
        iso_date(datetime(2026, 12, 13, 10, 0))


# --- create_draft / get_entry --------------------------------------------

def test_create_and_read_back_a_draft(conn, acct):
    lines = [Line(acct["Groceries"], debit=5420), Line(acct["Checking"], credit=5420)]
    entry_id = create_draft(conn, "2026-12-12", "  Groceries at market ", lines)
    entry = get_entry(conn, entry_id)
    assert entry.entry_date == "2026-12-12"
    assert entry.description == "Groceries at market"
    assert entry.status == "draft" and not entry.is_posted
    assert entry.posted_at is None
    assert entry.lines == tuple(lines)
    assert entry.total_debit == entry.total_credit == 5420


def test_drafts_may_be_unbalanced_or_incomplete(conn, acct):
    one_line = create_draft(conn, "2026-12-12", "Half done", [Line(acct["Rent"], debit=100)])
    no_lines = create_draft(conn, "2026-12-12", "Just a note")
    assert len(get_entry(conn, one_line).lines) == 1
    assert get_entry(conn, no_lines).lines == ()


@pytest.mark.parametrize("description", ["", "   ", None])
def test_description_required(conn, description):
    with pytest.raises(InvalidEntryError, match="description"):
        create_draft(conn, "2026-12-12", description)


def test_bad_date_rejected(conn):
    with pytest.raises(InvalidEntryError, match="date"):
        create_draft(conn, "2026-02-30", "Bad date")


def test_unknown_account_rejected_and_nothing_saved(conn, acct):
    with pytest.raises(AccountNotFoundError):
        create_draft(conn, "2026-12-12", "x", [Line(acct["Rent"], debit=1), Line(999, credit=1)])
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0


def test_lines_must_be_line_objects(conn, acct):
    with pytest.raises(InvalidEntryError, match="Line"):
        create_draft(conn, "2026-12-12", "x", [(acct["Rent"], 100, 0)])


def test_get_missing_entry(conn):
    with pytest.raises(EntryNotFoundError):
        get_entry(conn, 42)


# --- delete_draft ---------------------------------------------------------

def test_delete_draft_removes_its_lines(conn, acct):
    entry_id = create_draft(
        conn, "2026-12-12", "x", [Line(acct["Rent"], debit=1), Line(acct["Checking"], credit=1)]
    )
    delete_draft(conn, entry_id)
    with pytest.raises(EntryNotFoundError):
        get_entry(conn, entry_id)
    assert conn.execute("SELECT COUNT(*) FROM journal_lines").fetchone()[0] == 0


def test_delete_missing_draft(conn):
    with pytest.raises(EntryNotFoundError):
        delete_draft(conn, 42)


# --- The database backstop (raw SQL) -------------------------------------

@pytest.fixture
def draft_id(conn):
    return conn.execute(
        "INSERT INTO journal_entries (entry_date, description) VALUES ('2026-12-12', 'raw')"
    ).lastrowid


@pytest.mark.parametrize(
    "debit, credit",
    [(500, 500), (0, 0), (-500, 0), (0, -1)],
    ids=["both sides", "neither", "negative debit", "negative credit"],
)
def test_database_rejects_bad_line_sides(conn, acct, draft_id, debit, credit):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(
            "INSERT INTO journal_lines (entry_id, account_id, debit, credit) VALUES (?, ?, ?, ?)",
            (draft_id, acct["Rent"], debit, credit),
        )


@pytest.mark.parametrize("amount", [12.5, "12.50", "abc"])
def test_database_rejects_non_integer_amounts(conn, acct, draft_id, amount):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(
            "INSERT INTO journal_lines (entry_id, account_id, debit) VALUES (?, ?, ?)",
            (draft_id, acct["Rent"], amount),
        )


def test_database_stores_whole_float_as_integer(conn, acct, draft_id):
    # SQLite's INTEGER affinity turns 12.0 into the integer 12 before the CHECK runs.
    # Harmless (no fraction is lost), and the Python layer rejects floats anyway.
    conn.execute(
        "INSERT INTO journal_lines (entry_id, account_id, debit) VALUES (?, ?, 12.0)",
        (draft_id, acct["Rent"]),
    )
    assert tuple(conn.execute("SELECT typeof(debit), debit FROM journal_lines").fetchone()) == (
        "integer",
        12,
    )


def test_database_rejects_unknown_account(conn, draft_id):
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute(
            "INSERT INTO journal_lines (entry_id, account_id, debit) VALUES (?, 999, 100)",
            (draft_id,),
        )


@pytest.mark.parametrize("bad", ["2026-02-30", "20261213", "2026-12-13 10:00", "yesterday"])
def test_database_rejects_bad_dates(conn, bad):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(
            "INSERT INTO journal_entries (entry_date, description) VALUES (?, 'x')", (bad,)
        )


def test_database_rejects_blank_description(conn):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(
            "INSERT INTO journal_entries (entry_date, description) VALUES ('2026-12-12', '  ')"
        )


def test_account_with_lines_cannot_be_deleted(conn, acct, draft_id):
    conn.execute(
        "INSERT INTO journal_lines (entry_id, account_id, debit) VALUES (?, ?, 100)",
        (draft_id, acct["Rent"]),
    )
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("DELETE FROM accounts WHERE id = ?", (acct["Rent"],))
