"""Keyword rules: canonical keywords, add/delete/list, starter rules, database backstops."""

import sqlite3

import pytest

from ledger.accounts import create_account
from ledger.errors import AccountNotFoundError
from ledger.expenses import init_expense_schema
from ledger.expenses.errors import InvalidRuleError, RuleNotFoundError
from ledger.expenses.rules import (
    STARTER_INCOME_RULES,
    STARTER_RULES,
    add_rule,
    canonical_keyword,
    delete_rule,
    list_rules,
    rules_map,
    seed_keyword_rules,
)
from ledger.expenses.starter import seed_tracker_accounts
from ledger.seed import seed_chart_of_accounts


@pytest.fixture
def conn(conn):
    init_expense_schema(conn)
    return conn


@pytest.fixture
def seeded(conn):
    seed_chart_of_accounts(conn)
    seed_tracker_accounts(conn)
    return {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}


# --- canonical keywords ----------------------------------------------------------

@pytest.mark.parametrize(
    "text, keyword",
    [
        ("Swiggy", "swiggy"),
        ("  Swiggy   Instamart ", "swiggy instamart"),
        ("Domino's", "dominos"),
        ("D-Mart", "dmart"),
        ("1mg", "1mg"),
        ("7 Eleven", "7 eleven"),
    ],
)
def test_canonical_keyword(text, keyword):
    assert canonical_keyword(text) == keyword


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "letters or digits"),
        ("  !!  ", "letters or digits"),
        ("500", "at least one letter"),
        ("x" * 41, "too long"),
        ("cash", "already means something"),
        ("Credit Card", "already means something"),
        ("yesterday", "already means something"),
        ("last monday", "already means something"),
        ("on the", "already means something"),
        ("rs", "already means something"),
    ],
)
def test_bad_keywords(text, message):
    with pytest.raises(InvalidRuleError, match=message):
        canonical_keyword(text)


def test_keyword_containing_a_parser_word_is_fine():
    assert canonical_keyword("sunday market") == "sunday market"
    assert canonical_keyword("card shop") == "card shop"


# --- add, list, delete --------------------------------------------------------------

def test_add_and_list(conn, seeded):
    rid = add_rule(conn, "Haircut", seeded["Other Expenses"])
    add_rule(conn, "bigbasket", seeded["Groceries"])
    rules = list_rules(conn)
    assert [(r.keyword, r.account_name) for r in rules] == [
        ("bigbasket", "Groceries"), ("haircut", "Other Expenses")]
    assert rules[1].id == rid
    assert rules_map(conn) == {"haircut": seeded["Other Expenses"], "bigbasket": seeded["Groceries"]}


def test_duplicate_keyword_ignoring_case_and_spacing(conn, seeded):
    add_rule(conn, "Swiggy Instamart", seeded["Groceries"])
    with pytest.raises(InvalidRuleError, match="already a rule.*Groceries"):
        add_rule(conn, "  swiggy   INSTAMART", seeded["Dining Out"])


@pytest.mark.parametrize(
    "name, message",
    [
        ("Checking", "Checking is an asset account; rules need an expense or income account"),
        ("Credit Card", "Credit Card is a liability account"),
        ("Opening Balance", "Opening Balance is an equity account"),
    ],
)
def test_rule_needs_an_expense_or_income_account(conn, seeded, name, message):
    with pytest.raises(InvalidRuleError, match=message):
        add_rule(conn, "something", seeded[name])
    assert list_rules(conn) == []


def test_rule_can_point_at_an_income_account(conn, seeded):
    add_rule(conn, "Payroll", seeded["Salary"])
    add_rule(conn, "haircut", seeded["Other Expenses"])
    rules = list_rules(conn)
    assert [(r.keyword, r.account_name, r.account_type) for r in rules] == [
        ("haircut", "Other Expenses", "expense"),  # expense rules first, then income
        ("payroll", "Salary", "income"),
    ]
    assert rules_map(conn)["payroll"] == seeded["Salary"]
    assert rules_map(conn, types=("expense",)) == {"haircut": seeded["Other Expenses"]}


def test_rule_needs_an_existing_account(conn, seeded):
    with pytest.raises(AccountNotFoundError):
        add_rule(conn, "something", 999)


def test_delete(conn, seeded):
    rid = add_rule(conn, "haircut", seeded["Other Expenses"])
    delete_rule(conn, rid)
    assert list_rules(conn) == []
    with pytest.raises(RuleNotFoundError):
        delete_rule(conn, rid)


# --- starter rules --------------------------------------------------------------------

def test_starter_rules_cover_every_starter_expense_account():
    from ledger.seed import STARTER_ACCOUNTS

    expense_names = {n for n, t in STARTER_ACCOUNTS if t == "expense"}
    assert set(STARTER_RULES) == expense_names
    assert all(STARTER_RULES[n] for n in expense_names)


def test_starter_keywords_are_canonical_and_unique():
    keywords = [k for rules in (STARTER_RULES, STARTER_INCOME_RULES) for ks in rules.values() for k in ks]
    assert len(keywords) == len(set(keywords))
    assert all(canonical_keyword(k) == k for k in keywords)


def test_starter_rules_include_indian_merchants():
    keywords = {k for ks in STARTER_RULES.values() for k in ks}
    assert {"swiggy", "zomato", "blinkit", "zepto", "bigbasket", "dmart", "uber", "ola", "rapido",
            "irctc", "jio", "airtel", "flipkart", "myntra", "bookmyshow", "lic", "pharmeasy"} <= keywords


def test_starter_income_rules():
    from ledger.expenses.starter import TRACKER_ACCOUNTS
    from ledger.seed import STARTER_ACCOUNTS

    income_names = {n for n, t in (*STARTER_ACCOUNTS, *TRACKER_ACCOUNTS) if t == "income"}
    assert set(STARTER_INCOME_RULES) == income_names
    assert {"salary", "payroll", "bonus"} <= set(STARTER_INCOME_RULES["Salary"])
    assert {"gift", "gifted", "shagun"} <= set(STARTER_INCOME_RULES["Gifts Received"])
    assert "interest" in STARTER_INCOME_RULES["Interest"]
    assert "gift" not in STARTER_RULES["Other Expenses"]  # moved to Gifts Received


def test_seed_adds_income_rules_to_income_accounts(conn, seeded):
    seed_keyword_rules(conn)
    m = rules_map(conn)
    assert m["salary"] == m["bonus"] == seeded["Salary"]
    assert m["gift"] == m["shagun"] == seeded["Gifts Received"]
    assert m["interest"] == seeded["Interest"]


def test_seed_skips_an_income_starter_name_that_is_not_an_income_account(conn):
    create_account(conn, "Salary", "expense")  # odd, but yours
    assert seed_keyword_rules(conn) == 0


def test_seed_is_idempotent(conn, seeded):
    total = sum(len(k) for rules in (STARTER_RULES, STARTER_INCOME_RULES) for k in rules.values())
    assert seed_keyword_rules(conn) == total
    assert seed_keyword_rules(conn) == 0
    assert len(list_rules(conn)) == total


def test_seed_keeps_your_own_rules_and_skips_missing_accounts(conn):
    groceries = create_account(conn, "Groceries", "expense")
    food = create_account(conn, "Food", "expense")
    add_rule(conn, "swiggy", food)  # your choice wins over the starter rule
    added = seed_keyword_rules(conn)
    assert added == len(STARTER_RULES["Groceries"])  # only Groceries exists
    assert rules_map(conn)["swiggy"] == food
    assert rules_map(conn)["bigbasket"] == groceries


def test_seed_skips_a_starter_name_that_is_not_an_expense_account(conn):
    create_account(conn, "Rent", "income")  # e.g. you receive rent
    assert seed_keyword_rules(conn) == 0


# --- the database backstop ---------------------------------------------------------

@pytest.mark.parametrize("name", ["Checking", "Credit Card", "Opening Balance"])
def test_db_rejects_rule_for_other_account_types(conn, seeded, name):
    message = "must point at an expense or income account"
    with pytest.raises(sqlite3.IntegrityError, match=message):
        conn.execute("INSERT INTO keyword_rules (keyword, account_id) VALUES ('x', ?)", (seeded[name],))
    rid = add_rule(conn, "haircut", seeded["Other Expenses"])
    with pytest.raises(sqlite3.IntegrityError, match=message):
        conn.execute("UPDATE keyword_rules SET account_id = ? WHERE id = ?", (seeded[name], rid))


def test_db_rejects_rule_for_missing_account(conn, seeded):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO keyword_rules (keyword, account_id) VALUES ('x', 999)")


def test_db_accepts_income_rules(conn, seeded):
    conn.execute("INSERT INTO keyword_rules (keyword, account_id) VALUES ('payroll', ?)", (seeded["Salary"],))
    conn.execute("UPDATE keyword_rules SET account_id = ? WHERE keyword = 'payroll'", (seeded["Interest"],))
    assert rules_map(conn) == {"payroll": seeded["Interest"]}


def test_existing_ledger_gets_the_new_rule_triggers(conn, seeded):
    """A ledger made by the first tracker version had expense-only triggers; they're replaced."""
    conn.executescript("""
        DROP TRIGGER keyword_rule_insert_category;
        DROP TRIGGER keyword_rule_update_category;
        CREATE TRIGGER keyword_rule_insert_expense_only BEFORE INSERT ON keyword_rules
        WHEN (SELECT type FROM accounts WHERE id = NEW.account_id) IS NOT 'expense'
        BEGIN SELECT RAISE(ABORT, 'keyword rules must point at an expense account'); END;
    """)
    with pytest.raises(sqlite3.IntegrityError):
        add_rule(conn, "salary", seeded["Salary"])  # Python allows it; the old trigger doesn't
    init_expense_schema(conn)  # what the web app and `ledger init` do
    add_rule(conn, "salary", seeded["Salary"])
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert "keyword_rule_insert_expense_only" not in names
    assert {"keyword_rule_insert_category", "keyword_rule_update_category"} <= names


@pytest.mark.parametrize("keyword", ["Swiggy", " swiggy", "swiggy ", "swiggy  go", "dom's", "", "500"])
def test_db_rejects_non_canonical_keywords(conn, seeded, keyword):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO keyword_rules (keyword, account_id) VALUES (?, ?)",
                     (keyword, seeded["Groceries"]))


def test_db_rejects_duplicate_keyword(conn, seeded):
    add_rule(conn, "swiggy", seeded["Dining Out"])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO keyword_rules (keyword, account_id) VALUES ('swiggy', ?)", (seeded["Groceries"],))


def test_account_with_rules_must_stay_an_expense_or_income_account(conn, seeded):
    add_rule(conn, "haircut", seeded["Other Expenses"])
    add_rule(conn, "payroll", seeded["Salary"])
    for name in ("Other Expenses", "Salary"):
        with pytest.raises(sqlite3.IntegrityError, match="stay an expense or income account"):
            conn.execute("UPDATE accounts SET type = 'asset' WHERE id = ?", (seeded[name],))
    conn.execute("UPDATE accounts SET type = 'income' WHERE id = ?", (seeded["Other Expenses"],))  # still a category
    # an account without rules or lines can still change type, as before
    conn.execute("UPDATE accounts SET type = 'asset' WHERE id = ?", (seeded["Shopping"],))


def test_schema_is_idempotent_and_leaves_the_ledger_alone(conn, seeded):
    add_rule(conn, "haircut", seeded["Other Expenses"])
    init_expense_schema(conn)
    assert len(list_rules(conn)) == 1
    assert conn.execute("SELECT COUNT(*) FROM expense_settings").fetchone()[0] == 1
