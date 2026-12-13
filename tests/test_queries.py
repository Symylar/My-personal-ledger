import sqlite3
from datetime import date

import pytest

import ledger.entries
from ledger.entries import (
    Line,
    count_drafts,
    create_draft,
    get_entry,
    list_entries,
    post_entry,
    record_entry,
    reverse_entry,
    update_draft,
)
from ledger.errors import (
    AccountNotFoundError,
    EntryNotFoundError,
    InvalidEntryError,
    PostedEntryImmutableError,
)
from ledger.reports import account_balance, balances_by_account, totals_by_type


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 13))


def _pair(acct, debit_acct, credit_acct, amount):
    return [Line(acct[debit_acct], debit=amount), Line(acct[credit_acct], credit=amount)]


# --- update_draft -------------------------------------------------------------

def test_update_draft_replaces_header_and_all_lines(conn, acct):
    entry_id = create_draft(conn, "2026-12-01", "Old", _pair(acct, "Rent", "Checking", 100))
    new_lines = [
        Line(acct["Groceries"], debit=300),
        Line(acct["Rent"], debit=200),
        Line(acct["Credit Card"], credit=500),
    ]
    update_draft(conn, entry_id, "2026-12-02", "New", new_lines)
    entry = get_entry(conn, entry_id)
    assert (entry.entry_date, entry.description, entry.lines) == ("2026-12-02", "New", tuple(new_lines))
    assert entry.status == "draft"
    post_entry(conn, entry_id)  # the edited draft can be posted


def test_update_draft_refuses_posted_entries(conn, acct):
    entry_id = record_entry(conn, "2026-12-01", "Posted", _pair(acct, "Rent", "Checking", 100))
    with pytest.raises(PostedEntryImmutableError, match="cannot be edited"):
        update_draft(conn, entry_id, "2026-12-01", "Edited", _pair(acct, "Rent", "Checking", 999))
    assert get_entry(conn, entry_id).description == "Posted"


def test_update_draft_failure_changes_nothing(conn, acct):
    entry_id = create_draft(conn, "2026-12-01", "Keep", _pair(acct, "Rent", "Checking", 100))
    before = get_entry(conn, entry_id)
    with pytest.raises(AccountNotFoundError):
        update_draft(conn, entry_id, "2026-12-05", "Changed", [Line(999, debit=1)])
    assert get_entry(conn, entry_id) == before


def test_update_missing_draft(conn, acct):
    with pytest.raises(EntryNotFoundError):
        update_draft(conn, 42, "2026-12-01", "x", [])


def test_trigger_still_protects_posted_lines_during_update(conn, acct):
    # Even if the Python check were skipped, deleting a posted entry's lines fails.
    entry_id = record_entry(conn, "2026-12-01", "Posted", _pair(acct, "Rent", "Checking", 100))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM journal_lines WHERE entry_id = ?", (entry_id,))


# --- list_entries / count_drafts ----------------------------------------------

@pytest.fixture
def journal(conn, acct):
    ids = {}
    ids["rent"] = record_entry(conn, "2026-12-01", "Rent", _pair(acct, "Rent", "Checking", 145000))
    ids["groceries"] = record_entry(conn, "2026-12-12", "Groceries", _pair(acct, "Groceries", "Checking", 4520))
    ids["draft"] = create_draft(conn, "2026-12-12", "Electricity", _pair(acct, "Rent", "Credit Card", 8540))
    ids["reversal"] = reverse_entry(conn, ids["groceries"])  # dated 2026-12-13
    return ids


def test_list_entries_newest_first(conn, journal):
    assert [e.id for e in list_entries(conn)] == [
        journal["reversal"], journal["draft"], journal["groceries"], journal["rent"]
    ]


def test_list_entries_summary_fields(conn, journal):
    by_id = {e.id: e for e in list_entries(conn)}
    g = by_id[journal["groceries"]]
    assert (g.entry_date, g.description, g.status, g.total_debit) == ("2026-12-12", "Groceries", "posted", 4520)
    assert g.reversed_by_entry_id == journal["reversal"]
    assert by_id[journal["reversal"]].reverses_entry_id == journal["groceries"]


def test_list_entries_by_status(conn, journal):
    assert [e.id for e in list_entries(conn, status="draft")] == [journal["draft"]]
    assert journal["draft"] not in [e.id for e in list_entries(conn, status="posted")]


def test_list_entries_by_account(conn, acct, journal):
    assert {e.id for e in list_entries(conn, account_id=acct["Groceries"])} == {
        journal["groceries"], journal["reversal"]
    }
    assert list_entries(conn, account_id=acct["Salary"]) == []


def test_list_entries_limit(conn, journal):
    assert len(list_entries(conn, limit=2)) == 2


@pytest.mark.parametrize("kwargs", [dict(status="void"), dict(limit=0), dict(limit=1.5), dict(limit=True)])
def test_list_entries_rejects_bad_filters(conn, kwargs):
    with pytest.raises(InvalidEntryError):
        list_entries(conn, **kwargs)


def test_count_drafts(conn, journal):
    assert count_drafts(conn) == 1


# --- balances_by_account / totals_by_type --------------------------------------

def test_balances_by_account_match_account_balance(conn, acct, journal):
    rows = balances_by_account(conn)
    assert {r.name for r in rows} == set(acct)
    for r in rows:
        assert r.balance == account_balance(conn, r.account_id)
    checking = next(r for r in rows if r.name == "Checking")
    assert (checking.debit, checking.credit) == (4520, 145000 + 4520)


def test_totals_by_type(conn, journal):
    totals = totals_by_type(conn)
    assert set(totals) == {"asset", "liability", "equity", "income", "expense"}
    assert totals["asset"] == -145000  # rent paid with no income yet
    assert totals["expense"] == 145000  # groceries reversed, draft excluded
    assert totals["liability"] == totals["equity"] == totals["income"] == 0
    assert totals["asset"] == totals["liability"] + totals["equity"] + totals["income"] - totals["expense"]


def test_totals_by_type_as_of(conn, journal):
    assert totals_by_type(conn, as_of="2026-12-12")["expense"] == 145000 + 4520
