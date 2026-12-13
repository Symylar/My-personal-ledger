from datetime import date

import pytest

import ledger.entries
from ledger.cli import main
from ledger.db import connect
from ledger.reports import account_balance, trial_balance
from ledger.expenses.starter import TRACKER_ACCOUNTS
from ledger.seed import STARTER_ACCOUNTS

TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "ledger.sqlite3")


@pytest.fixture
def run(db, capsys):
    """Run the CLI against the temp ledger; return (exit code, stdout, stderr)."""

    def _run(*args):
        code = main(["--db", db, *args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return _run


@pytest.fixture
def seeded(run):
    assert run("init", "--seed")[0] == 0
    return run


def _count(db, sql):
    conn = connect(db)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


# --- init ---------------------------------------------------------------------

def test_init_seed_creates_starter_accounts(run, db):
    code, out, _ = run("init", "--seed")
    assert code == 0
    assert f"Added {len(STARTER_ACCOUNTS)} starter accounts" in out
    assert "Added tracker accounts: Gifts Received, Gift Card" in out
    assert _count(db, "SELECT COUNT(*) FROM accounts") == len(STARTER_ACCOUNTS) + len(TRACKER_ACCOUNTS)


def test_init_seed_twice_changes_nothing(seeded, db):
    code, out, _ = seeded("init", "--seed")
    assert code == 0 and "Added 0 starter accounts" in out and "tracker accounts" not in out
    assert _count(db, "SELECT COUNT(*) FROM accounts") == len(STARTER_ACCOUNTS) + len(TRACKER_ACCOUNTS)


def test_init_without_seed_has_no_accounts(run, db):
    assert run("init")[0] == 0
    assert _count(db, "SELECT COUNT(*) FROM accounts") == 0


def test_commands_need_an_existing_ledger(run, db):
    code, _, err = run("accounts", "list")
    assert code == 1 and "run `ledger init` first" in err


def test_ledger_path_from_environment(tmp_path, monkeypatch, capsys):
    path = tmp_path / "env.sqlite3"
    monkeypatch.setenv("LEDGER_DB", str(path))
    assert main(["init"]) == 0
    assert path.exists()


# --- accounts -------------------------------------------------------------------

def test_accounts_add_and_list(run):
    run("init")
    code, out, _ = run("accounts", "add", "Pet Care", "expense")
    assert code == 0 and "Pet Care (expense)" in out
    code, out, _ = run("accounts", "list")
    assert "Pet Care" in out and "expense" in out and "0.00" in out


def test_accounts_add_duplicate_is_an_error(seeded):
    code, _, err = seeded("accounts", "add", "groceries", "expense")
    assert code == 1 and "already exists" in err


def test_accounts_add_unknown_type_is_bad_usage(seeded):
    with pytest.raises(SystemExit) as exc:
        seeded("accounts", "add", "Salary2", "revenue")
    assert exc.value.code == 2


def test_accounts_list_by_type(seeded):
    _, out, _ = seeded("accounts", "list", "--type", "liability")
    assert "Credit Card" in out and "Groceries" not in out


# --- entry add / show -----------------------------------------------------------

def test_entry_add_posts_a_balanced_entry(seeded, db):
    code, out, _ = seeded(
        "entry", "add", "--date", "2026-12-12", "--desc", "Groceries at market",
        "--debit", "Groceries", "54.20", "--credit", "Checking", "54.20",
    )
    assert code == 0 and out.strip() == "Posted entry #1"
    assert _count(db, "SELECT COUNT(*) FROM journal_entries WHERE status = 'posted'") == 1


def test_entry_add_unbalanced_fails_and_saves_nothing(seeded, db):
    code, out, err = seeded(
        "entry", "add", "--date", "2026-12-12", "--desc", "Oops",
        "--debit", "Groceries", "50", "--credit", "Checking", "45",
    )
    assert code == 1 and out == ""
    assert "debits 50.00" in err and "credits 45.00" in err
    assert _count(db, "SELECT COUNT(*) FROM journal_entries") == 0


def test_entry_add_draft(seeded, db):
    code, out, _ = seeded(
        "entry", "add", "--desc", "Half done", "--debit", "Rent", "100", "--draft",
    )
    assert code == 0 and "Saved draft #1" in out
    assert _count(db, "SELECT COUNT(*) FROM journal_entries WHERE status = 'draft'") == 1


def test_entry_add_date_defaults_to_today(seeded):
    seeded("entry", "add", "--desc", "x", "--debit", "Rent", "1", "--credit", "Cash", "1")
    _, out, _ = seeded("entry", "show", "1")
    assert "2026-12-13" in out


def test_entry_add_split_and_case_insensitive_names(seeded, db):
    code, _, _ = seeded(
        "entry", "add", "--date", "2026-12-01", "--desc", "Split",
        "--debit", "rent", "1450", "--debit", "GROCERIES", "38.75",
        "--credit", "credit card", "1,488.75",
    )
    assert code == 0


@pytest.mark.parametrize(
    "args, message",
    [
        (["--debit", "Nope", "1", "--credit", "Cash", "1"], "no account named 'Nope'"),
        (["--debit", "Rent", "1.234", "--credit", "Cash", "1.234"], "not a valid amount"),
        (["--debit", "Rent", "-5", "--credit", "Cash", "-5"], "negative"),
        (["--date", "2026-02-30", "--debit", "Rent", "1", "--credit", "Cash", "1"], "not a valid date"),
    ],
)
def test_entry_add_bad_input(seeded, db, args, message):
    code, _, err = seeded("entry", "add", "--desc", "x", *args)
    assert code == 1 and message in err
    assert _count(db, "SELECT COUNT(*) FROM journal_entries") == 0


def test_entry_show(seeded):
    seeded("entry", "add", "--date", "2026-12-12", "--desc", "Groceries",
           "--debit", "Groceries", "54.20", "--credit", "Checking", "54.20")
    code, out, _ = seeded("entry", "show", "1")
    assert code == 0
    assert "Entry #1  2026-12-12  Groceries  [posted" in out
    assert "Groceries" in out and "Checking" in out and out.count("54.20") == 4


def test_entry_show_missing(seeded):
    code, _, err = seeded("entry", "show", "99")
    assert code == 1 and "no journal entry with id 99" in err


# --- post / delete / reverse ---------------------------------------------------------

def test_post_a_draft(seeded):
    seeded("entry", "add", "--desc", "d", "--debit", "Rent", "1", "--credit", "Cash", "1", "--draft")
    code, out, _ = seeded("entry", "post", "1")
    assert code == 0 and "Posted entry #1" in out


def test_delete_a_draft(seeded, db):
    seeded("entry", "add", "--desc", "d", "--debit", "Rent", "1", "--draft")
    code, out, _ = seeded("entry", "delete", "1")
    assert code == 0 and "Deleted draft #1" in out
    assert _count(db, "SELECT COUNT(*) FROM journal_entries") == 0


def test_delete_a_posted_entry_fails(seeded, db):
    seeded("entry", "add", "--desc", "p", "--debit", "Rent", "1", "--credit", "Cash", "1")
    code, _, err = seeded("entry", "delete", "1")
    assert code == 1 and "reverse it instead" in err
    assert _count(db, "SELECT COUNT(*) FROM journal_entries") == 1


def test_reverse_is_dated_today(seeded):
    seeded("entry", "add", "--date", "2026-01-05", "--desc", "Groceries",
           "--debit", "Groceries", "45.20", "--credit", "Checking", "45.20")
    code, out, _ = seeded("entry", "reverse", "1")
    assert code == 0 and out.strip() == "Posted reversal #2 of #1, dated 2026-12-13"


def test_reverse_has_no_date_option(seeded):
    with pytest.raises(SystemExit) as exc:
        seeded("entry", "reverse", "1", "--date", "2026-01-05")
    assert exc.value.code == 2


def test_reverse_twice_fails(seeded):
    seeded("entry", "add", "--desc", "p", "--debit", "Rent", "1", "--credit", "Cash", "1")
    seeded("entry", "reverse", "1")
    code, _, err = seeded("entry", "reverse", "1")
    assert code == 1 and "already reversed" in err


# --- journal / balance / trial balance ------------------------------------------------

@pytest.fixture
def month(seeded):
    seeded("entry", "add", "--date", "2026-12-01", "--desc", "Opening",
           "--debit", "Checking", "5000", "--credit", "Opening Balance", "5000")
    seeded("entry", "add", "--date", "2026-12-02", "--desc", "Salary",
           "--debit", "Checking", "4200", "--credit", "Salary", "4200")
    seeded("entry", "add", "--date", "2026-12-03", "--desc", "Rent",
           "--debit", "Rent", "1450", "--credit", "Checking", "1450")
    seeded("entry", "add", "--date", "2026-12-04", "--desc", "Draft groceries",
           "--debit", "Groceries", "99", "--credit", "Checking", "99", "--draft")
    return seeded


def test_journal_lists_newest_first(month):
    code, out, _ = month("journal")
    assert code == 0
    descriptions = [line for line in out.splitlines()[2:]]
    assert "Draft groceries" in descriptions[0] and "Opening" in descriptions[-1]


def test_journal_filters(month):
    _, out, _ = month("journal", "--status", "draft")
    assert "Draft groceries" in out and "Salary" not in out
    _, out, _ = month("journal", "--account", "Rent")
    assert "Rent" in out and "Salary" not in out
    _, out, _ = month("journal", "--limit", "1")
    assert len(out.splitlines()) == 3


def test_balance_matches_library(month, db):
    code, out, _ = month("balance", "Checking")
    conn = connect(db)
    checking_id = conn.execute("SELECT id FROM accounts WHERE name = 'Checking'").fetchone()[0]
    expected = account_balance(conn, checking_id)
    conn.close()
    assert code == 0 and out.strip() == "Checking (asset): 7,750.00" and expected == 775000


def test_balance_as_of(month):
    _, out, _ = month("balance", "Checking", "--as-of", "2026-12-01")
    assert out.strip() == "Checking (asset): 5,000.00 as of 2026-12-01"


def test_trial_balance_matches_library(month, db):
    code, out, _ = month("trial-balance")
    conn = connect(db)
    tb = trial_balance(conn)
    conn.close()
    assert code == 0 and out.strip().endswith("Balanced")
    totals = next(line for line in out.splitlines() if line.startswith("Totals"))
    assert totals.split()[-2:] == ["9,200.00", "9,200.00"]
    assert tb.total_debit == 920000
    assert "Groceries" not in out  # zero balance hidden (draft not counted)


def test_trial_balance_all_shows_zero_rows(month):
    _, out, _ = month("trial-balance", "--all")
    assert "Groceries" in out


# --- usage -------------------------------------------------------------------------------

@pytest.mark.parametrize("argv", [[], ["nonsense"], ["entry"], ["entry", "show", "abc"]])
def test_bad_usage_exits_2(db, argv):
    with pytest.raises(SystemExit) as exc:
        main(["--db", db, *argv])
    assert exc.value.code == 2


def test_not_equal_sign_falls_back_on_limited_consoles():
    from ledger.cli import _printable

    class Cp1252:
        encoding = "cp1252"

    class Utf8:
        encoding = "utf-8"

    assert _printable("debits 1.00 ≠ credits 2.00", Cp1252()) == "debits 1.00 != credits 2.00"
    assert _printable("debits 1.00 ≠ credits 2.00", Utf8()) == "debits 1.00 ≠ credits 2.00"


def test_entry_add_accepts_indian_grouping_and_shows_it(seeded, db):
    code, out, _ = seeded("entry", "add", "--desc", "Rent", "--debit", "Rent", "1,00,000",
                          "--credit", "Checking", "₹1,00,000.00")
    assert code == 0, out
    code, out, _ = seeded("trial-balance")
    assert "1,00,000.00" in out and "₹" not in out  # Indian grouping, no rupee sign on the console


def test_init_seed_adds_starter_keyword_rules(run, db):
    from ledger.expenses.rules import STARTER_INCOME_RULES, STARTER_RULES, list_rules

    code, out, _ = run("init", "--seed")
    assert code == 0 and "starter keyword rules" in out
    conn = connect(db)
    total = sum(len(k) for rules in (STARTER_RULES, STARTER_INCOME_RULES) for k in rules.values())
    assert len(list_rules(conn)) == total  # the tracker accounts exist, so the gift rules are added too
    conn.close()
    assert "Added 0 starter keyword rules" in run("init", "--seed")[1]  # safe to repeat


def test_init_seed_sets_default_paid_from(run, db):
    from ledger.expenses.settings import get_default_paid_from

    assert "pays from Checking" in run("init", "--seed")[1]
    conn = connect(db)
    checking = conn.execute("SELECT id FROM accounts WHERE name = 'Checking'").fetchone()[0]
    assert get_default_paid_from(conn) == checking
    conn.close()


def test_init_seed_sets_default_received_into(run, db):
    from ledger.expenses.settings import get_default_received_into

    out = run("init", "--seed")[1]
    assert "receives income into Checking" in out
    conn = connect(db)
    checking = conn.execute("SELECT id FROM accounts WHERE name = 'Checking'").fetchone()[0]
    assert get_default_received_into(conn) == checking
    conn.close()
    assert "receives income" not in run("init", "--seed")[1]  # only the first time


# --- user add (DESIGN.md §11) ------------------------------------------------------

import secrets  # noqa: E402

from ledger.auth.users import authenticate, count_users  # noqa: E402


@pytest.fixture
def prompts(monkeypatch):
    """Answer getpass prompts from a list; record the prompts shown."""
    shown = []

    def install(*answers):
        queue = list(answers)

        def fake_getpass(prompt=""):
            shown.append(prompt)
            if not queue:
                raise EOFError
            return queue.pop(0)

        monkeypatch.setattr("ledger.cli.getpass.getpass", fake_getpass)
        return shown

    return install


def _users(db):
    conn = connect(db)
    try:
        return count_users(conn)
    finally:
        conn.close()


def test_user_add_asks_twice_and_stores_a_hash(seeded, db, prompts):
    password = secrets.token_urlsafe(12)
    shown = prompts(password, password)
    code, out, err = seeded("user", "add", "tester")
    assert code == 0, err
    assert shown == ["Password for tester: ", "Repeat the password: "]
    assert "Added user #1 tester" in out
    assert password not in out and password not in err
    conn = connect(db)
    try:
        assert authenticate(conn, "tester", password).username == "tester"
        stored = conn.execute("SELECT password_hash FROM users").fetchone()[0]
        assert password not in stored and stored.count("$") == 2
    finally:
        conn.close()


def test_user_add_uses_getpass_so_nothing_is_echoed(seeded, monkeypatch):
    import ledger.cli

    assert ledger.cli.getpass.getpass is __import__("getpass").getpass


def test_user_add_mismatch_adds_nobody(seeded, db, prompts):
    prompts(secrets.token_urlsafe(12), secrets.token_urlsafe(12))
    code, out, err = seeded("user", "add", "tester")
    assert code == 1 and "didn't match" in err
    assert _users(db) == 0


def test_user_add_short_password_is_refused_before_repeat(seeded, db, prompts):
    shown = prompts("tiny", "tiny")
    code, out, err = seeded("user", "add", "tester")
    assert code == 1 and "at least 8 characters" in err
    assert "tiny" not in err and "tiny" not in out  # never echoed
    assert len(shown) == 1
    assert _users(db) == 0


def test_user_add_duplicate_name_ignoring_case(seeded, db, prompts):
    password = secrets.token_urlsafe(12)
    prompts(password, password, password, password)
    assert seeded("user", "add", "tester")[0] == 0
    code, out, err = seeded("user", "add", "TESTER")
    assert code == 1 and "already exists" in err
    assert _users(db) == 1


def test_user_add_bad_name_is_refused_before_any_prompt(seeded, db, prompts):
    shown = prompts()
    code, out, err = seeded("user", "add", "two words")
    assert code == 1 and "only letters" in err
    assert shown == []


def test_user_add_no_input(seeded, db, prompts):
    prompts()
    code, out, err = seeded("user", "add", "tester")
    assert code == 1 and "no password given" in err
    assert _users(db) == 0


def test_user_add_needs_a_ledger(run, prompts):
    prompts()
    code, out, err = run("user", "add", "tester")
    assert code == 1 and "ledger init" in err


def test_user_add_works_on_a_ledger_made_before_login(run, db, prompts):
    from ledger.db import init_schema

    conn = connect(db)
    init_schema(conn)
    conn.close()
    password = secrets.token_urlsafe(12)
    prompts(password, password)
    assert run("user", "add", "tester")[0] == 0
    assert _users(db) == 1


def test_init_creates_users_table(run, db):
    assert run("init")[0] == 0
    assert _users(db) == 0
