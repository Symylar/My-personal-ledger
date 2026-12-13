import sqlite3

import pytest

from ledger.entries import Line, create_draft, record_entry, reverse_entry
from ledger.errors import AccountNotFoundError, InvalidEntryError
from ledger.reports import account_balance, trial_balance


@pytest.fixture
def books(conn, acct):
    """A small month of personal finance, all posted, plus one draft."""
    A = acct

    def post(day, desc, *lines):
        return record_entry(conn, f"2026-12-{day:02d}", desc, list(lines))

    post(1, "Opening balance", Line(A["Checking"], debit=500000), Line(A["Opening Balance"], credit=500000))
    post(2, "Salary", Line(A["Checking"], debit=420000), Line(A["Salary"], credit=420000))
    post(3, "Rent", Line(A["Rent"], debit=145000), Line(A["Checking"], credit=145000))
    post(10, "Groceries on card", Line(A["Groceries"], debit=5420), Line(A["Credit Card"], credit=5420))
    post(20, "Card payment", Line(A["Credit Card"], debit=3000), Line(A["Checking"], credit=3000))
    create_draft(conn, "2026-12-21", "Draft: not counted",
                 [Line(A["Groceries"], debit=99999), Line(A["Checking"], credit=99999)])
    return A


def test_balances_on_each_accounts_normal_side(conn, books):
    A = books
    assert account_balance(conn, A["Checking"]) == 500000 + 420000 - 145000 - 3000  # asset: debit-normal
    assert account_balance(conn, A["Credit Card"]) == 5420 - 3000  # liability: credit-normal
    assert account_balance(conn, A["Opening Balance"]) == 500000  # equity: credit-normal
    assert account_balance(conn, A["Salary"]) == 420000  # income: credit-normal
    assert account_balance(conn, A["Groceries"]) == 5420  # expense: debit-normal, draft excluded


def test_drafts_are_excluded(conn, books):
    assert account_balance(conn, books["Groceries"]) == 5420


def test_account_with_no_entries_has_zero_balance(conn, acct):
    assert account_balance(conn, acct["Rent"]) == 0


def test_balance_of_missing_account(conn):
    with pytest.raises(AccountNotFoundError):
        account_balance(conn, 999)


def test_as_of_cuts_off_by_entry_date(conn, books):
    A = books
    assert account_balance(conn, A["Checking"], as_of="2026-12-01") == 500000
    assert account_balance(conn, A["Checking"], as_of="2026-12-02") == 920000  # inclusive
    assert account_balance(conn, A["Credit Card"], as_of="2026-12-15") == 5420
    assert account_balance(conn, A["Checking"], as_of="2026-11-30") == 0


def test_bad_as_of_date(conn, books):
    with pytest.raises(InvalidEntryError):
        account_balance(conn, books["Checking"], as_of="31/12/2026")


def test_trial_balance_totals_match(conn, books):
    tb = trial_balance(conn)
    assert tb.is_balanced
    assert tb.total_debit == tb.total_credit == 772000 + 145000 + 5420  # checking + rent + groceries


def test_trial_balance_rows(conn, books):
    rows = {r.name: (r.type, r.debit, r.credit) for r in trial_balance(conn).rows}
    assert rows == {
        "Checking": ("asset", 772000, 0),
        "Credit Card": ("liability", 0, 2420),
        "Opening Balance": ("equity", 0, 500000),
        "Salary": ("income", 0, 420000),
        "Groceries": ("expense", 5420, 0),
        "Rent": ("expense", 145000, 0),
    }


def test_trial_balance_is_ordered_by_type_then_name(conn, books):
    assert [r.name for r in trial_balance(conn).rows] == [
        "Checking", "Credit Card", "Opening Balance", "Salary", "Groceries", "Rent"
    ]


def test_trial_balance_as_of(conn, books):
    tb = trial_balance(conn, as_of="2026-12-01")
    assert tb.as_of == "2026-12-01"
    assert tb.is_balanced and tb.total_debit == 500000


def test_empty_ledger_trial_balance(conn):
    tb = trial_balance(conn)
    assert tb.rows == () and tb.total_debit == tb.total_credit == 0 and tb.is_balanced


def test_accounting_equation_holds(conn, books):
    by_type = {"asset": 0, "liability": 0, "equity": 0, "income": 0, "expense": 0}
    for row in trial_balance(conn).rows:
        by_type[row.type] += account_balance(conn, row.account_id)
    assert by_type["asset"] == (
        by_type["liability"] + by_type["equity"] + by_type["income"] - by_type["expense"]
    )


def test_reversal_shows_in_reports(conn, books, monkeypatch):
    import ledger.entries
    from datetime import date

    monkeypatch.setattr(ledger.entries, "_today", lambda: date(2026, 12, 31))
    rent_id = conn.execute("SELECT id FROM journal_entries WHERE description = 'Rent'").fetchone()[0]
    reverse_entry(conn, rent_id)
    assert account_balance(conn, books["Rent"]) == 0
    assert account_balance(conn, books["Rent"], as_of="2026-12-30") == 145000  # before the reversal
    assert trial_balance(conn).is_balanced


# --- account_type_frozen ----------------------------------------------------

def test_type_of_used_account_cannot_change(conn, books):
    with pytest.raises(sqlite3.IntegrityError, match="type cannot change"):
        conn.execute("UPDATE accounts SET type = 'asset' WHERE id = ?", (books["Groceries"],))


def test_type_of_account_used_only_in_a_draft_cannot_change(conn, acct):
    create_draft(conn, "2026-12-01", "d", [Line(acct["Rent"], debit=1)])
    with pytest.raises(sqlite3.IntegrityError, match="type cannot change"):
        conn.execute("UPDATE accounts SET type = 'asset' WHERE id = ?", (acct["Rent"],))


def test_type_of_unused_account_can_change(conn, acct):
    conn.execute("UPDATE accounts SET type = 'asset' WHERE id = ?", (acct["Rent"],))


def test_used_account_can_still_be_renamed(conn, books):
    conn.execute("UPDATE accounts SET name = 'Food' WHERE id = ?", (books["Groceries"],))
