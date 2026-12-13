"""Keyword rules: a keyword maps to an expense or income account (DESIGN.md §9.4, §10.3).

Matching ignores case and works on whole words (see vocab.canonical_words);
when several keywords match, the longest wins (see quickadd.match_keyword).
"""

import sqlite3
from dataclasses import dataclass

from ledger.accounts import get_account, get_account_by_name
from ledger.db import transaction
from ledger.errors import AccountNotFoundError
from ledger.expenses.errors import InvalidRuleError, RuleNotFoundError
from ledger.expenses.vocab import canonical_words, is_reserved

MAX_KEYWORD_LENGTH = 40

RULE_TYPES = ("expense", "income")  # a rule names what money was spent on, or where it came from


@dataclass(frozen=True)
class KeywordRule:
    id: int
    keyword: str
    account_id: int
    account_name: str
    account_type: str  # "expense" or "income"


def canonical_keyword(text: str) -> str:
    """Normalise a keyword: 'Swiggy  Instamart' -> 'swiggy instamart'.

    Raises InvalidRuleError if nothing usable is left, it has no letter, it is
    too long, or it is made only of words the quick-add parser already uses.
    """
    if not isinstance(text, str):
        raise InvalidRuleError("keyword must be text")
    words = canonical_words(text)
    keyword = " ".join(words)
    if not keyword:
        raise InvalidRuleError("keyword must contain letters or digits")
    if not any(c.isalpha() for c in keyword):
        raise InvalidRuleError(f"keyword {text.strip()!r} needs at least one letter")
    if len(keyword) > MAX_KEYWORD_LENGTH:
        raise InvalidRuleError(f"keyword is too long (at most {MAX_KEYWORD_LENGTH} characters)")
    if is_reserved(words):
        raise InvalidRuleError(
            f"{keyword!r} already means something to quick add (a payment, date or filler word)"
        )
    return keyword


def _category_account(conn: sqlite3.Connection, account_id: int):
    account = get_account(conn, account_id)  # AccountNotFoundError if missing
    if account.type not in RULE_TYPES:
        article = "an" if account.type[0] in "aeiou" else "a"
        raise InvalidRuleError(
            f"{account.name} is {article} {account.type} account; rules need an expense or income account"
        )
    return account


def add_rule(conn: sqlite3.Connection, keyword: str, account_id: int) -> int:
    """Add a rule and return its id."""
    keyword = canonical_keyword(keyword)
    with transaction(conn):
        _category_account(conn, account_id)
        existing = conn.execute(
            "SELECT a.name FROM keyword_rules r JOIN accounts a ON a.id = r.account_id "
            "WHERE r.keyword = ?",
            (keyword,),
        ).fetchone()
        if existing:
            raise InvalidRuleError(f"there is already a rule for {keyword!r} (→ {existing['name']})")
        cur = conn.execute(
            "INSERT INTO keyword_rules (keyword, account_id) VALUES (?, ?)", (keyword, account_id)
        )
        return cur.lastrowid


def delete_rule(conn: sqlite3.Connection, rule_id: int) -> None:
    with transaction(conn):
        cur = conn.execute("DELETE FROM keyword_rules WHERE id = ?", (rule_id,))
        if cur.rowcount == 0:
            raise RuleNotFoundError(f"no keyword rule with id {rule_id}")


def list_rules(conn: sqlite3.Connection) -> list[KeywordRule]:
    """All rules: expense rules then income rules, each by account name then keyword."""
    rows = conn.execute(
        "SELECT r.id, r.keyword, r.account_id, a.name AS account_name, a.type AS account_type "
        "FROM keyword_rules r JOIN accounts a ON a.id = r.account_id "
        "ORDER BY a.type = 'income', a.name, r.keyword"
    )
    return [
        KeywordRule(r["id"], r["keyword"], r["account_id"], r["account_name"], r["account_type"])
        for r in rows
    ]


def rules_map(conn: sqlite3.Connection, types: tuple[str, ...] = RULE_TYPES) -> dict[str, int]:
    """keyword -> account id, the form the parser takes. All rules unless types narrows it."""
    marks = ", ".join("?" for _ in types)
    rows = conn.execute(
        "SELECT r.keyword, r.account_id FROM keyword_rules r JOIN accounts a ON a.id = r.account_id "
        f"WHERE a.type IN ({marks})",
        tuple(types),
    )
    return {r["keyword"]: r["account_id"] for r in rows}


# Starter rules for the starter expense accounts (seed.STARTER_ACCOUNTS),
# including common Indian merchants. Longer keywords beat shorter ones, so
# "swiggy instamart" (Groceries) wins over "swiggy" (Dining Out).
STARTER_RULES: dict[str, tuple[str, ...]] = {
    "Rent": ("rent", "house rent", "landlord", "pg rent", "society maintenance"),
    "Groceries": (
        "groceries", "grocery", "vegetables", "veggies", "fruits", "milk", "kirana", "supermarket",
        "bigbasket", "big basket", "blinkit", "zepto", "instamart", "swiggy instamart",
        "dmart", "jiomart", "reliance fresh", "more supermarket", "natures basket", "amazon fresh",
        "flipkart minutes", "country delight",
    ),
    "Utilities": (
        "electricity", "electricity bill", "power bill", "water bill", "gas bill", "lpg", "cylinder",
        "piped gas", "bescom", "tata power", "adani electricity", "mseb",
    ),
    "Transport": (
        "uber", "ola", "rapido", "auto", "rickshaw", "cab", "taxi", "metro", "bus", "train", "irctc",
        "petrol", "diesel", "fuel", "parking", "toll", "fastag", "fastag recharge", "redbus",
        "namma yatri", "flight", "indigo",
    ),
    "Dining Out": (
        "dinner", "lunch", "breakfast", "coffee", "tea", "chai", "snacks", "restaurant", "cafe",
        "zomato", "swiggy", "dominos", "pizza", "mcdonalds", "kfc", "burger king", "starbucks",
        "haldirams", "biryani", "dosa", "eatsure", "chaayos", "third wave coffee",
    ),
    "Health": (
        "medicine", "medicines", "pharmacy", "chemist", "doctor", "hospital", "clinic", "dentist",
        "lab test", "apollo", "apollo pharmacy", "pharmeasy", "netmeds", "1mg", "tata 1mg", "practo",
        "medplus", "gym", "cultfit",
    ),
    "Insurance": (
        "insurance", "insurance premium", "lic", "health insurance", "car insurance",
        "bike insurance", "term insurance", "policybazaar",
    ),
    "Phone & Internet": (
        "recharge", "mobile recharge", "jio", "airtel", "vodafone idea", "bsnl", "broadband", "wifi",
        "internet", "act fibernet", "data pack", "postpaid bill",
    ),
    "Entertainment": (
        "movie", "movies", "cinema", "pvr", "inox", "bookmyshow", "netflix", "amazon prime",
        "prime video", "hotstar", "jiohotstar", "spotify", "youtube premium", "concert", "gaming",
    ),
    "Shopping": (
        "amazon", "flipkart", "myntra", "ajio", "meesho", "nykaa", "tata cliq", "croma",
        "reliance digital", "decathlon", "ikea", "clothes", "shoes", "lifestyle", "westside",
    ),
    "Other Expenses": ("misc", "miscellaneous", "donation"),
}

# Starter income rules (§10.3), for the starter income accounts and the
# tracker's Gifts Received (expenses.starter.TRACKER_ACCOUNTS).
STARTER_INCOME_RULES: dict[str, tuple[str, ...]] = {
    "Salary": ("salary", "payroll", "bonus", "stipend", "paycheck"),
    "Gifts Received": ("gift", "gifted", "shagun", "gift money"),
    "Interest": ("interest", "fd interest", "savings interest"),
    "Other Income": ("cashback", "dividend"),
}


def seed_keyword_rules(conn: sqlite3.Connection) -> int:
    """Add any starter rules (expense and income) that are missing. Returns how many were added.

    Safe to repeat: keywords that already exist (whatever their account) are
    skipped, and so are accounts that don't exist or aren't of the expected
    type (a "Rent" income account doesn't get the rent expense keywords).
    """
    added = 0
    starter = [(name, "expense", kws) for name, kws in STARTER_RULES.items()]
    starter += [(name, "income", kws) for name, kws in STARTER_INCOME_RULES.items()]
    with transaction(conn):
        existing = set(rules_map(conn))
        for account_name, expected_type, keywords in starter:
            try:
                account = get_account_by_name(conn, account_name)
            except AccountNotFoundError:
                continue
            if account.type != expected_type:
                continue
            for keyword in keywords:
                if keyword in existing:
                    continue
                add_rule(conn, keyword, account.id)
                existing.add(keyword)
                added += 1
    return added
