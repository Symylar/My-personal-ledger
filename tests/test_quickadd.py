"""Quick-add parser (pure) and record_expense (database)."""

import inspect
import sqlite3
from datetime import date

import pytest

import ledger.entries
from ledger.accounts import create_account
from ledger.entries import get_entry
from ledger.errors import AccountNotFoundError
from ledger.expenses import init_expense_schema
from ledger.expenses import quickadd
from ledger.expenses.errors import InvalidRuleError, QuickAddError
from ledger.expenses.quickadd import (
    load_context,
    match_keyword,
    parse_for,
    parse_quick_add,
    payment_accounts,
    record_expense,
)
from ledger.expenses.rules import add_rule, rules_map, seed_keyword_rules
from ledger.expenses.settings import set_default_paid_from
from ledger.reports import account_balance
from ledger.seed import seed_chart_of_accounts

TODAY = date(2026, 12, 13)  # a Sunday

# Account ids for the pure tests; any integers will do.
CHECKING, CASH, CARD = 1, 2, 3
DINING, GROCERIES, TRANSPORT, RENT, SHOPPING, PHONE = 10, 11, 12, 13, 14, 15

RULES = {
    "dinner": DINING, "lunch": DINING, "swiggy": DINING, "zomato": DINING, "tea": DINING,
    "groceries": GROCERIES, "swiggy instamart": GROCERIES, "amazon fresh": GROCERIES,
    "big basket": GROCERIES, "dominos": DINING, "dmart": GROCERIES,
    "uber": TRANSPORT, "fastag recharge": TRANSPORT,
    "rent": RENT, "amazon": SHOPPING, "recharge": PHONE, "7 eleven": GROCERIES,
}
PAYMENTS = {
    "cash": CASH, "card": CARD, "credit card": CARD, "cc": CARD, "debit card": CHECKING,
    "upi": CHECKING, "gpay": CHECKING, "phonepe": CHECKING, "bank": CHECKING, "netbanking": CHECKING,
}


def parse(text, *, rules=RULES, payments=PAYMENTS, default=CHECKING, today=TODAY):
    return parse_quick_add(text, today=today, rules=rules, payment_accounts=payments, default_paid_from=default)


# --- the examples from the brief ---------------------------------------------------

def test_spent_500_on_dinner():
    p = parse("spent 500 on dinner")
    assert (p.amount, p.expense_account_id, p.paid_from_account_id, p.entry_date) == (50000, DINING, CHECKING, TODAY)
    assert p.description == "Dinner" and p.keyword == "dinner" and p.is_complete


def test_uber_230_cash():
    p = parse("uber 230 cash")
    assert (p.amount, p.expense_account_id, p.paid_from_account_id, p.entry_date) == (23000, TRANSPORT, CASH, TODAY)
    assert p.payment_word == "cash" and p.description == "Uber"


def test_1200_groceries_yesterday():
    p = parse("1,200 groceries yesterday")
    assert (p.amount, p.expense_account_id, p.paid_from_account_id) == (120000, GROCERIES, CHECKING)
    assert p.entry_date == date(2026, 12, 12) and p.description == "Groceries"


# --- amounts -----------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, paise",
    [
        ("dinner 500", 50000),
        ("dinner 54.20", 5420),
        ("dinner 54.5", 5450),
        ("rent 1,00,000", 10000000),
        ("rent 100,000", 10000000),
        ("rent 12,34,567.50", 123456750),
        ("dinner ₹500", 50000),
        ("dinner ₹ 500", 50000),
        ("dinner rs 500", 50000),
        ("dinner Rs.500", 50000),
        ("dinner rs. 500", 50000),
        ("dinner INR 500", 50000),
        ("dinner 500rs", 50000),
        ("dinner 500/-", 50000),
        ("dinner 500 rupees", 50000),
        ("dinner 500.", 50000),  # end of sentence
        ("dinner (500)", 50000),
    ],
)
def test_amount_forms(text, paise):
    assert parse(text).amount == paise


@pytest.mark.parametrize(
    "text, message",
    [
        ("dinner", "couldn't find an amount"),
        ("dinner with friends", "couldn't find an amount"),
        ("dinner 500 tea 20", "more than one amount (500 and 20)"),
        ("dinner 0", "more than zero"),
        ("dinner 0.00", "more than zero"),
        ("rent 1,00,00", "isn't a valid amount"),
        ("dinner 54.205", "isn't a valid amount"),
        ("dinner 1.2.3", "isn't a valid amount"),
        ("", "Type what you spent"),
        ("   ", "Type what you spent"),
    ],
)
def test_amount_errors(text, message):
    with pytest.raises(QuickAddError, match=message.replace("(", r"\(").replace(")", r"\)")):
        parse(text)


def test_negative_amount_is_not_an_amount():
    with pytest.raises(QuickAddError):
        parse("dinner -500")


def test_amount_is_an_int_never_a_float():
    p = parse("dinner 0.10")
    assert type(p.amount) is int and p.amount == 10


# --- keyword matching ----------------------------------------------------------------

def test_case_insensitive():
    assert parse("SPENT 500 ON DINNER").expense_account_id == DINING
    assert parse("Uber 230").expense_account_id == TRANSPORT


def test_longest_match_wins():
    assert parse("swiggy instamart 650").expense_account_id == GROCERIES
    assert parse("swiggy 650").expense_account_id == DINING
    assert parse("amazon fresh 900").expense_account_id == GROCERIES
    assert parse("amazon 900").expense_account_id == SHOPPING
    assert parse("fastag recharge 500").expense_account_id == TRANSPORT
    assert parse("recharge 239").expense_account_id == PHONE


def test_longest_match_wins_wherever_it_appears():
    # "zomato" (6) beats "dinner" (6)? Same length: the earlier one wins.
    assert parse("dinner on zomato 400").keyword == "dinner"
    assert parse("zomato dinner 400").keyword == "zomato"
    # a longer keyword later in the sentence still beats a shorter earlier one
    assert parse("tea at big basket 120").keyword == "big basket"


def test_whole_words_only():
    p = parse("team outing 2000")  # "tea" must not match "team"
    assert p.needs_category and p.keyword is None


def test_punctuation_and_apostrophes():
    assert parse("Domino's 450").expense_account_id == DINING
    assert parse("D-Mart, 1,450!").expense_account_id == GROCERIES
    assert parse("dinner, 500.").amount == 50000


def test_keywords_with_digits():
    p = parse("7 eleven 120")
    assert p.expense_account_id == GROCERIES and p.amount == 12000


def test_match_keyword_helper():
    assert match_keyword("Swiggy Instamart order", RULES) == ("swiggy instamart", GROCERIES)
    assert match_keyword("nothing here", RULES) is None


# --- paid from ------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, account, word",
    [
        ("dinner 500 cash", CASH, "cash"),
        ("dinner 500 card", CARD, "card"),
        ("dinner 500 credit card", CARD, "credit card"),
        ("dinner 500 on cc", CARD, "cc"),
        ("dinner 500 debit card", CHECKING, "debit card"),  # longer phrase beats "card"
        ("dinner 500 via UPI", CHECKING, "upi"),
        ("dinner 500 gpay", CHECKING, "gpay"),
        ("CASH dinner 500", CASH, "cash"),
    ],
)
def test_payment_words_override_default(text, account, word):
    p = parse(text, default=CARD if account != CARD else CASH)
    assert p.paid_from_account_id == account and p.payment_word == word


def test_default_used_without_payment_word():
    assert parse("dinner 500", default=CARD).paid_from_account_id == CARD


def test_no_default_and_no_word_asks():
    p = parse("dinner 500", default=None)
    assert p.paid_from_account_id is None and p.needs_paid_from and not p.is_complete


def test_conflicting_payment_words():
    with pytest.raises(QuickAddError, match="different accounts"):
        parse("dinner 500 cash card")


def test_same_account_twice_is_fine():
    assert parse("dinner 500 card credit card").paid_from_account_id == CARD


def test_payment_word_for_missing_account():
    payments = dict(PAYMENTS, cash=None)
    with pytest.raises(QuickAddError, match="means Cash, but there's no such"):
        parse("dinner 500 cash", payments=payments)


# --- dates ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected",
    [
        ("dinner 500", TODAY),
        ("dinner 500 today", TODAY),
        ("dinner 500 yesterday", date(2026, 12, 12)),
        ("dinner 500 day before yesterday", date(2026, 12, 11)),
        ("dinner 500 on saturday", date(2026, 12, 12)),
        ("dinner 500 monday", date(2026, 12, 7)),
        ("dinner 500 last monday", date(2026, 12, 7)),
        ("dinner 500 mon", date(2026, 12, 7)),
        ("dinner 500 sunday", date(2026, 12, 6)),  # today is Sunday: the one before
        ("dinner 500 2026-11-30", date(2026, 11, 30)),
        ("dinner 500 01/12", date(2026, 12, 1)),  # day first
        ("dinner 500 1/12/2026", date(2026, 12, 1)),
        ("dinner 500 25/12/25", date(2025, 12, 25)),
        ("dinner 500 25/12", date(2025, 12, 25)),  # no year and it would be future: last year
    ],
)
def test_dates(text, expected):
    assert parse(text).entry_date == expected


@pytest.mark.parametrize(
    "text, message",
    [
        ("dinner 500 yesterday monday", "more than one date"),
        ("dinner 500 2027-01-01", "in the future"),
        ("dinner 500 31/02", "isn't a real date"),
        ("dinner 500 2026-02-30", "isn't a real date"),
    ],
)
def test_date_errors(text, message):
    with pytest.raises(QuickAddError, match=message):
        parse(text)


def test_date_words_are_not_in_the_description():
    assert parse("dinner with priya 500 yesterday upi").description == "Dinner with priya"


# --- description and suggestion ------------------------------------------------------------

@pytest.mark.parametrize(
    "text, description",
    [
        ("spent 500 on dinner", "Dinner"),
        ("paid 230 for uber", "Uber"),
        ("lunch at swiggy 450 card", "Lunch at swiggy"),
        ("500 cash", ""),
        ("spent rs 500 on the haircut yesterday", "Haircut"),
        ("Haircut at Looks salon 300", "Haircut at Looks salon"),
    ],
)
def test_description(text, description):
    assert parse(text).description == description


def test_unknown_category_suggests_the_leftover_words():
    p = parse("300 haircut")
    assert p.needs_category and p.expense_account_id is None
    assert p.amount == 30000 and p.suggested_keyword == "haircut"
    assert parse("spent 900 on Hair Cut at salon").suggested_keyword == "hair cut at salon"


def test_no_suggestion_when_nothing_is_left():
    assert parse("500 cash").suggested_keyword == ""


# --- purity ------------------------------------------------------------------------------

def test_parser_takes_everything_as_arguments():
    params = inspect.signature(parse_quick_add).parameters
    assert list(params) == [
        "text", "today", "rules", "payment_accounts", "default_paid_from",
        "income_accounts", "receipt_accounts", "default_received_into",  # income (§10.5)
    ]


def test_parser_does_not_read_the_clock(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: pytest.fail("parser read the clock"))
    assert parse("dinner 500 yesterday", today=date(2030, 1, 1)).entry_date == date(2029, 12, 31)


def test_parser_does_not_change_its_inputs():
    rules, payments = dict(RULES), dict(PAYMENTS)
    parse("uber 230 cash", rules=rules, payments=payments)
    assert rules == RULES and payments == PAYMENTS


# --- database wrappers ---------------------------------------------------------------------

@pytest.fixture
def ledger_db(conn, monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)
    init_expense_schema(conn)
    seed_chart_of_accounts(conn)
    seed_keyword_rules(conn)
    acc = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}
    set_default_paid_from(conn, acc["Checking"])
    return conn, acc


def test_payment_accounts_resolve_by_name(ledger_db):
    conn, acc = ledger_db
    resolved = payment_accounts(conn)
    assert resolved["cash"] == acc["Cash"] and resolved["card"] == acc["Credit Card"]
    assert resolved["upi"] == acc["Checking"]


def test_payment_account_of_the_wrong_type_is_none(conn):
    init_expense_schema(conn)
    create_account(conn, "Cash", "expense")
    assert payment_accounts(conn)["cash"] is None


def test_load_context(ledger_db):
    conn, acc = ledger_db
    ctx = load_context(conn)
    assert ctx.today == TODAY and ctx.default_paid_from == acc["Checking"]
    assert ctx.rules == rules_map(conn)  # expense and income rules
    assert ctx.income_accounts == {acc[n] for n in ("Salary", "Interest", "Other Income")}


def test_parse_for_uses_the_ledgers_rules(ledger_db):
    conn, acc = ledger_db
    p = parse_for(conn, "uber 230 cash")
    assert (p.expense_account_id, p.paid_from_account_id) == (acc["Transport"], acc["Cash"])
    p = parse_for(conn, "swiggy instamart 650")
    assert p.expense_account_id == acc["Groceries"]


def test_record_expense_posts_a_balanced_entry(ledger_db):
    conn, acc = ledger_db
    p = parse_for(conn, "uber 230 cash")
    entry_id = record_expense(conn, amount=p.amount, expense_account_id=p.expense_account_id,
                              paid_from_account_id=p.paid_from_account_id, entry_date=p.entry_date,
                              description=p.description)
    e = get_entry(conn, entry_id)
    assert e.is_posted and e.entry_date == "2026-12-13" and e.description == "Uber"
    assert {(l.account_id, l.debit, l.credit) for l in e.lines} == {
        (acc["Transport"], 23000, 0), (acc["Cash"], 0, 23000)}
    assert account_balance(conn, acc["Transport"]) == 23000
    assert account_balance(conn, acc["Cash"]) == -23000


def test_record_expense_blank_description_uses_the_category(ledger_db):
    conn, acc = ledger_db
    entry_id = record_expense(conn, amount=100, expense_account_id=acc["Groceries"],
                              paid_from_account_id=acc["Cash"], entry_date=TODAY, description="  ")
    assert get_entry(conn, entry_id).description == "Groceries"


def test_record_expense_can_remember_a_rule(ledger_db):
    conn, acc = ledger_db
    record_expense(conn, amount=30000, expense_account_id=acc["Other Expenses"],
                   paid_from_account_id=acc["Checking"], entry_date=TODAY,
                   description="Haircut", remember_keyword="Haircut")
    assert rules_map(conn)["haircut"] == acc["Other Expenses"]
    assert parse_for(conn, "haircut 350").expense_account_id == acc["Other Expenses"]


def test_bad_rule_means_nothing_is_posted(ledger_db):
    conn, acc = ledger_db
    with pytest.raises(InvalidRuleError):
        record_expense(conn, amount=100, expense_account_id=acc["Groceries"],
                       paid_from_account_id=acc["Cash"], entry_date=TODAY, remember_keyword="swiggy")
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0


@pytest.mark.parametrize(
    "change, error, message",
    [
        ({"amount": 0}, QuickAddError, "more than zero"),
        ({"amount": 12.5}, Exception, "integer"),
        ({"expense_account_id": "Checking"}, QuickAddError, "isn't an expense account"),
        ({"paid_from_account_id": "Groceries"}, QuickAddError, "isn't an asset or liability"),
        ({"entry_date": "2026-12-14"}, QuickAddError, "in the future"),
        ({"expense_account_id": 999}, AccountNotFoundError, "999"),
    ],
)
def test_record_expense_checks(ledger_db, change, error, message):
    conn, acc = ledger_db
    args = dict(amount=100, expense_account_id=acc["Groceries"], paid_from_account_id=acc["Cash"],
                entry_date=TODAY, description="x", remember_keyword="newword")
    for key, value in change.items():
        args[key] = acc[value] if isinstance(value, str) and value in acc else value
    with pytest.raises(error, match=message):
        record_expense(conn, **args)
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0
    assert "newword" not in rules_map(conn)


def test_the_core_backstop_still_applies(ledger_db):
    conn, acc = ledger_db
    entry_id = record_expense(conn, amount=100, expense_account_id=acc["Groceries"],
                              paid_from_account_id=acc["Cash"], entry_date=TODAY)
    with pytest.raises(sqlite3.IntegrityError, match="posted entries cannot be changed"):
        conn.execute("UPDATE journal_entries SET description = 'x' WHERE id = ?", (entry_id,))


def test_quickadd_never_writes_sql_to_the_ledger_tables():
    source = inspect.getsource(quickadd)
    assert "INSERT" not in source and "UPDATE" not in source and "DELETE" not in source
