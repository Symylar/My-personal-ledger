"""Quick add for income (DESIGN.md §10.5): the pure parser, then record_income."""

import sqlite3
from datetime import date

import pytest

import ledger.entries
from ledger.accounts import create_account
from ledger.entries import get_entry
from ledger.errors import InvalidAmountError
from ledger.expenses import init_expense_schema
from ledger.expenses.errors import InvalidRuleError, QuickAddError
from ledger.expenses.quickadd import (
    load_context,
    match_keyword,
    parse_for,
    parse_quick_add,
    receipt_accounts,
    record_income,
)
from ledger.expenses.rules import add_rule, rules_map, seed_keyword_rules
from ledger.expenses.settings import set_default_paid_from, set_default_received_into
from ledger.expenses.starter import seed_tracker_accounts
from ledger.expenses.vocab import PAYMENT_WORDS
from ledger.reports import account_balance
from ledger.seed import seed_chart_of_accounts

TODAY = date(2026, 12, 13)

CHECKING, CASH, CARD, SAVINGS, GIFT_CARD = 1, 2, 3, 4, 5
DINING, TEA_SHOP, GROCERIES = 10, 11, 12
SALARY, GIFTS, INTEREST, OTHER_INCOME = 20, 21, 22, 23

RULES = {
    "dinner": DINING, "tea": DINING, "groceries": GROCERIES,
    "salary": SALARY, "payroll": SALARY, "bonus": SALARY,
    "gift": GIFTS, "gifted": GIFTS, "shagun": GIFTS,
    "interest": INTEREST, "fd interest": INTEREST, "cashback": OTHER_INCOME,
}
INCOME = frozenset({SALARY, GIFTS, INTEREST, OTHER_INCOME})
PAYMENTS = {
    "cash": CASH, "savings": SAVINGS, "gift card": GIFT_CARD,
    "card": CARD, "credit card": CARD, "cc": CARD, "debit card": CHECKING,
    "upi": CHECKING, "gpay": CHECKING, "phonepe": CHECKING, "bank": CHECKING, "netbanking": CHECKING,
}
RECEIPTS = {**PAYMENTS, "card": None, "credit card": None, "cc": None}  # a credit card is a liability


def parse(text, *, rules=RULES, payments=PAYMENTS, receipts=RECEIPTS, default=CHECKING, received=CHECKING):
    return parse_quick_add(
        text, today=TODAY, rules=rules, payment_accounts=payments, default_paid_from=default,
        income_accounts=INCOME, receipt_accounts=receipts, default_received_into=received,
    )


# --- the examples from the brief -------------------------------------------------------

def test_salary_85000():
    p = parse("salary 85,000")
    assert (p.kind, p.amount, p.income_account_id, p.received_into_account_id) == ("income", 8500000, SALARY, CHECKING)
    assert p.money_account_id == CHECKING and p.is_complete
    assert p.description == "Salary" and p.keyword == "salary" and p.expense_account_id is None


def test_got_5000_gift_from_uncle_in_cash():
    p = parse("got 5,000 gift from uncle in cash")
    assert (p.kind, p.amount, p.income_account_id, p.received_into_account_id) == ("income", 500000, GIFTS, CASH)
    assert p.payment_word == "cash" and p.description == "Gift from uncle" and p.is_complete


def test_gift_card_2000_from_priya():
    p = parse("gift card 2,000 from Priya")
    assert (p.kind, p.amount, p.income_account_id, p.received_into_account_id) == ("income", 200000, GIFTS, GIFT_CARD)
    assert p.keyword == "gift" and p.payment_word == "gift card"
    assert p.description == "Gift card from Priya"  # the phrase is also the category, so it stays


def test_dinner_600_gift_card():
    p = parse("dinner 600 gift card")
    assert (p.kind, p.amount, p.expense_account_id, p.paid_from_account_id) == ("expense", 60000, DINING, GIFT_CARD)
    assert p.payment_word == "gift card" and p.description == "Dinner"


# --- kind ------------------------------------------------------------------------------

def test_expense_keyword_gives_an_expense():
    p = parse("groceries 900")
    assert p.kind == "expense" and p.money_account_id == CHECKING and p.income_account_id is None


def test_no_keyword_means_kind_unknown():
    p = parse("300 haircut")
    assert p.kind is None and p.needs_category and not p.is_complete
    assert p.expense_account_id is None and p.income_account_id is None
    # both defaults are offered, so either answer can be posted without asking again
    assert (p.paid_from_account_id, p.received_into_account_id) == (CHECKING, CHECKING)


def test_without_income_accounts_every_rule_is_an_expense():
    p = parse_quick_add("salary 100", today=TODAY, rules=RULES, payment_accounts=PAYMENTS, default_paid_from=CHECKING)
    assert p.kind == "expense"  # the §9 behaviour when no income accounts are given


@pytest.mark.parametrize(
    "text, account",
    [
        ("bonus 20,000", SALARY),
        ("payroll credited 85000", SALARY),
        ("received shagun 1100", GIFTS),
        ("gifted 500 by aunt", GIFTS),
        ("fd interest 1,250 savings", INTEREST),
        ("interest 75", INTEREST),
        ("cashback 49", OTHER_INCOME),
    ],
)
def test_income_keywords(text, account):
    p = parse(text)
    assert p.kind == "income" and p.income_account_id == account


# --- received into ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, account",
    [
        ("salary 85,000", CHECKING),
        ("salary 85,000 cash", CASH),
        ("salary 85,000 savings", SAVINGS),
        ("salary 85,000 into savings", SAVINGS),
        ("salary 85,000 bank", CHECKING),
        ("shagun 2,100 gift card", GIFT_CARD),
    ],
)
def test_money_words_override_the_received_into_default(text, account):
    assert parse(text).received_into_account_id == account


def test_received_into_default_is_separate_from_paid_from():
    p = parse("salary 1000", default=CARD, received=SAVINGS)
    assert p.received_into_account_id == SAVINGS
    p = parse("dinner 100", default=CARD, received=SAVINGS)
    assert p.paid_from_account_id == CARD


def test_no_received_into_default_means_ask():
    p = parse("salary 1000", received=None)
    assert p.kind == "income" and p.needs_received_into and not p.is_complete
    assert p.paid_from_account_id == CHECKING  # irrelevant for income


@pytest.mark.parametrize("word", ["card", "credit card", "cc"])
def test_income_cannot_go_into_a_credit_card(word):
    with pytest.raises(QuickAddError, match="Income can't go into Credit Card.*asset account"):
        parse(f"salary 1000 {word}")


def test_income_money_word_for_a_missing_account():
    with pytest.raises(QuickAddError, match="“savings” means Savings, but there's no such asset account"):
        parse("salary 1000 savings", payments={**PAYMENTS, "savings": None}, receipts={**RECEIPTS, "savings": None})


def test_expense_with_a_card_still_works():
    assert parse("dinner 600 card").paid_from_account_id == CARD


def test_unknown_kind_with_a_credit_card_leaves_received_into_open():
    p = parse("300 haircut card")
    assert p.kind is None and p.paid_from_account_id == CARD and p.received_into_account_id is None


def test_receipt_accounts_default_to_payment_accounts():
    p = parse_quick_add("salary 100 savings", today=TODAY, rules=RULES, payment_accounts=PAYMENTS,
                        default_paid_from=CHECKING, income_accounts=INCOME)
    assert p.received_into_account_id == SAVINGS


# --- gift card and keywords inside money phrases --------------------------------------------

@pytest.mark.parametrize(
    "text, kind, category, account",
    [
        ("tea 50 gift card", "expense", DINING, GIFT_CARD),  # "tea" is shorter than "gift", but free
        ("gift card 2000", "income", GIFTS, GIFT_CARD),
        ("2000 on gift card", "income", GIFTS, GIFT_CARD),
        ("gift 2000 gift card", "income", GIFTS, GIFT_CARD),  # a free "gift" wins as usual
        ("groceries 900 using gift card", "expense", GROCERIES, GIFT_CARD),
        ("gift 1000 card", "income", None, None),  # "card" alone is the credit card: error below
    ],
)
def test_gift_card(text, kind, category, account):
    if category is None:
        with pytest.raises(QuickAddError, match="Credit Card"):
            parse(text)
        return
    p = parse(text)
    assert (p.kind, p.category_account_id, p.money_account_id) == (kind, category, account)


def test_gift_card_without_a_gift_rule_asks_for_the_category():
    rules = {k: v for k, v in RULES.items() if k != "gift"}
    p = parse("gift card 2,000 from Priya", rules=rules)
    assert p.needs_category and p.payment_word == "gift card" and p.description == "Priya"
    assert (p.paid_from_account_id, p.received_into_account_id) == (GIFT_CARD, GIFT_CARD)


def test_a_keyword_that_contains_a_money_word_still_wins():
    rules = {**RULES, "bank charges": DINING}
    p = parse("bank charges 200", rules=rules)
    assert p.keyword == "bank charges" and p.paid_from_account_id == CHECKING and p.payment_word is None


def test_match_keyword_knows_money_phrases():
    assert match_keyword("gift card 2000", RULES) == ("gift", GIFTS)  # nothing else matches
    assert match_keyword("tea 50 gift card", RULES) == ("tea", DINING)
    assert match_keyword("tea 50 gift card", RULES, money_phrases={}) == ("gift", GIFTS)  # plain longest


def test_new_money_words_and_filler_words():
    assert PAYMENT_WORDS["savings"] == "Savings" and PAYMENT_WORDS["gift card"] == "Gift Card"
    with pytest.raises(InvalidRuleError, match="already means something"):
        from ledger.expenses.rules import canonical_keyword

        canonical_keyword("received")


def test_parser_error_mentions_income_too():
    with pytest.raises(QuickAddError, match="salary 85,000"):
        parse("   ")


# --- the database wrappers -----------------------------------------------------------------

@pytest.fixture
def ledger_db(conn, monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)
    init_expense_schema(conn)
    seed_chart_of_accounts(conn)
    seed_tracker_accounts(conn)
    seed_keyword_rules(conn)
    acc = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}
    set_default_paid_from(conn, acc["Credit Card"])
    set_default_received_into(conn, acc["Checking"])
    return conn, acc


def test_receipt_accounts_are_assets_only(ledger_db):
    conn, acc = ledger_db
    r = receipt_accounts(conn)
    assert (r["cash"], r["savings"], r["gift card"], r["upi"]) == (acc["Cash"], acc["Savings"], acc["Gift Card"], acc["Checking"])
    assert r["card"] is None and r["credit card"] is None


def test_load_context_has_the_income_settings(ledger_db):
    conn, acc = ledger_db
    ctx = load_context(conn)
    assert ctx.default_received_into == acc["Checking"] and ctx.default_paid_from == acc["Credit Card"]
    assert acc["Gifts Received"] in ctx.income_accounts and acc["Groceries"] not in ctx.income_accounts


@pytest.mark.parametrize(
    "text, category, account",
    [
        ("salary 85,000", "Salary", "Checking"),
        ("got 5,000 gift from uncle in cash", "Gifts Received", "Cash"),
        ("gift card 2,000 from Priya", "Gifts Received", "Gift Card"),
        ("dinner 600 gift card", "Dining Out", "Gift Card"),
        ("dinner 600", "Dining Out", "Credit Card"),
    ],
)
def test_parse_for_with_the_starter_rules(ledger_db, text, category, account):
    conn, acc = ledger_db
    p = parse_for(conn, text)
    assert (p.category_account_id, p.money_account_id) == (acc[category], acc[account])


def test_record_income_posts_a_balanced_entry(ledger_db):
    conn, acc = ledger_db
    p = parse_for(conn, "got 5,000 gift from uncle in cash")
    entry_id = record_income(conn, amount=p.amount, income_account_id=p.income_account_id,
                             received_into_account_id=p.received_into_account_id,
                             entry_date=p.entry_date, description=p.description)
    entry = get_entry(conn, entry_id)
    assert entry.is_posted and entry.description == "Gift from uncle" and entry.entry_date == "2026-12-13"
    assert [(l.account_id, l.debit, l.credit) for l in entry.lines] == [
        (acc["Cash"], 500000, 0), (acc["Gifts Received"], 0, 500000)]
    assert account_balance(conn, acc["Cash"]) == 500000
    assert account_balance(conn, acc["Gifts Received"]) == 500000  # income grows with credits


def test_record_income_blank_description_uses_the_account(ledger_db):
    conn, acc = ledger_db
    entry_id = record_income(conn, amount=100, income_account_id=acc["Interest"],
                             received_into_account_id=acc["Savings"], entry_date=TODAY)
    assert get_entry(conn, entry_id).description == "Interest"


def test_record_income_can_remember_a_rule(ledger_db):
    conn, acc = ledger_db
    record_income(conn, amount=1500000, income_account_id=acc["Other Income"],
                  received_into_account_id=acc["Checking"], entry_date=TODAY,
                  description="Freelance", remember_keyword="Freelance")
    assert rules_map(conn)["freelance"] == acc["Other Income"]
    assert parse_for(conn, "freelance 9000").kind == "income"


def test_record_income_bad_rule_means_nothing_is_posted(ledger_db):
    conn, acc = ledger_db
    before = conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]
    with pytest.raises(InvalidRuleError):
        record_income(conn, amount=100, income_account_id=acc["Salary"],
                      received_into_account_id=acc["Checking"], entry_date=TODAY, remember_keyword="cash")
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == before


@pytest.mark.parametrize(
    "change, message",
    [
        ({"income_account_id": "Groceries"}, "isn't an income account"),
        ({"income_account_id": "Checking"}, "isn't an income account"),
        ({"received_into_account_id": "Credit Card"}, "isn't an asset account"),
        ({"received_into_account_id": "Salary"}, "isn't an asset account"),
        ({"amount": 0}, "more than zero"),
        ({"entry_date": "2026-12-14"}, "in the future"),
    ],
)
def test_record_income_checks(ledger_db, change, message):
    conn, acc = ledger_db
    args = {"amount": 100, "income_account_id": acc["Salary"], "received_into_account_id": acc["Checking"],
            "entry_date": TODAY}
    for key, value in change.items():
        args[key] = acc[value] if key.endswith("_id") else value
    with pytest.raises(QuickAddError, match=message):
        record_income(conn, **args)
    assert conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0


def test_record_income_float_amount_is_refused(ledger_db):
    conn, acc = ledger_db
    with pytest.raises(InvalidAmountError):
        record_income(conn, amount=100.0, income_account_id=acc["Salary"],
                      received_into_account_id=acc["Checking"], entry_date=TODAY)


def test_income_rules_on_a_ledger_without_the_tracker_accounts(conn, monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)
    init_expense_schema(conn)
    seed_chart_of_accounts(conn)
    seed_keyword_rules(conn)  # no Gifts Received yet: the gift rules are skipped
    assert parse_for(conn, "gift 500").needs_category
    with pytest.raises(QuickAddError, match="“gift card” means Gift Card, but there's no such"):
        parse_for(conn, "dinner 600 gift card")
    create_account(conn, "Gift Card", "asset")
    assert parse_for(conn, "dinner 600 gift card").kind == "expense"


def test_core_backstop_still_applies_to_income(ledger_db):
    conn, acc = ledger_db
    entry_id = record_income(conn, amount=100, income_account_id=acc["Salary"],
                             received_into_account_id=acc["Checking"], entry_date=TODAY)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE journal_lines SET credit = 5 WHERE entry_id = ?", (entry_id,))
