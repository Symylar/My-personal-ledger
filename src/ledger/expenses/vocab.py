"""Words the quick-add parser understands, and how text is reduced to words.

Shared by the parser (which uses these words) and by keyword rules (which
must not clash with them).
"""

import re

_NON_WORD_RE = re.compile(r"[^a-z0-9]")


def canonical_word(token: str) -> str:
    """'Domino's' -> 'dominos', 'D-Mart' -> 'dmart', '₹' -> ''."""
    return _NON_WORD_RE.sub("", token.lower())


def canonical_words(text: str) -> tuple[str, ...]:
    """Split on whitespace and reduce each piece to a-z0-9, dropping empty ones."""
    return tuple(w for w in (canonical_word(t) for t in text.split()) if w)


# Money words name the account money came from (an expense) or went into
# (income), overriding the defaults. Each maps to the name of a starter
# account; longer phrases win ("debit card" or "gift card" over "card").
PAYMENT_WORDS: dict[str, str] = {
    "cash": "Cash",
    "savings": "Savings",
    "gift card": "Gift Card",
    "card": "Credit Card",
    "credit card": "Credit Card",
    "cc": "Credit Card",
    "debit card": "Checking",
    "upi": "Checking",
    "gpay": "Checking",
    "phonepe": "Checking",
    "bank": "Checking",
    "netbanking": "Checking",
}

WEEKDAYS: dict[str, int] = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}

# Relative dates: phrase -> days before today.
RELATIVE_DAYS: dict[str, int] = {
    "today": 0,
    "yesterday": 1,
    "day before yesterday": 2,
}

DATE_WORDS = frozenset(RELATIVE_DAYS) | frozenset(WEEKDAYS) | frozenset(f"last {d}" for d in WEEKDAYS)

# Currency words next to the amount ("rs 500", "500 rupees").
CURRENCY_WORDS = frozenset({"rs", "inr", "rupee", "rupees"})

# Trimmed from both ends of the description ("spent 500 on dinner" -> "dinner").
FILLER_WORDS = frozenset({
    "spent", "spend", "paid", "pay", "bought", "buy", "on", "for", "at", "to", "via",
    "by", "using", "with", "in", "from", "the", "a", "an", "of", "and", "towards",
    "got", "get", "received", "receive", "credited", "earned", "into",
})

RESERVED_PHRASES = frozenset(PAYMENT_WORDS) | DATE_WORDS | CURRENCY_WORDS | FILLER_WORDS


def is_reserved(keyword_words: tuple[str, ...]) -> bool:
    """True if a keyword is a parser phrase, or made only of parser words."""
    if " ".join(keyword_words) in RESERVED_PHRASES:
        return True
    return all(w in RESERVED_PHRASES for w in keyword_words)
