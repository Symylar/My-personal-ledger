"""Quick add: turn a sentence like "uber 230 cash" into an expense entry.

parse_quick_add is a pure function: no database, no clock, no AI. It gets the
keyword rules, payment-word accounts, default paid-from account and today's
date as arguments, so every case is easy to unit test (DESIGN.md §9.6).

load_context and record_expense are the thin database wrappers around it.
record_expense posts through entries.record_entry, so every ledger rule applies.
"""

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping

from ledger import entries
from ledger.accounts import get_account, get_account_by_name
from ledger.db import transaction
from ledger.entries import Line, record_entry
from ledger.errors import AccountNotFoundError
from ledger.expenses.errors import InvalidRuleError, QuickAddError
from ledger.expenses.rules import add_rule, canonical_keyword, rules_map
from ledger.expenses.settings import PAID_FROM_TYPES, get_default_paid_from
from ledger.expenses.vocab import (
    CURRENCY_WORDS,
    FILLER_WORDS,
    PAYMENT_WORDS,
    RELATIVE_DAYS,
    WEEKDAYS,
    canonical_word,
)
from ledger.inr import RUPEE, parse_inr_amount
from ledger.money import require_int_amount

_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)(?:\.\d{1,2})?"
_PREFIX = rf"(?:{RUPEE}|rs\.?|inr)?"
_SUFFIX = rf"(?:/-|rs\.?|{RUPEE})?"
_AMOUNT_RE = re.compile(rf"^{_PREFIX}(?P<number>{_NUMBER}){_SUFFIX}$", re.IGNORECASE)
# Looks like someone typed a number, even if it's malformed ("1,00,00").
_NUMBERISH_RE = re.compile(rf"^{_PREFIX}\d[\d,.]*{_SUFFIX}$", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DAY_FIRST_RE = re.compile(r"^(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?$")

_STRIP_CHARS = ",.!?;:()\"'"


@dataclass(frozen=True)
class ParsedExpense:
    amount: int  # paise, > 0
    entry_date: date
    description: str  # may be empty when only an amount was given
    expense_account_id: int | None  # None: no keyword matched, ask for a category
    keyword: str | None  # the rule keyword that matched
    paid_from_account_id: int | None  # None: no payment word and no default, ask
    payment_word: str | None  # e.g. "cash", if one was used
    suggested_keyword: str  # leftover words as a keyword, to offer as a new rule ("" if none)

    @property
    def needs_category(self) -> bool:
        return self.expense_account_id is None

    @property
    def needs_paid_from(self) -> bool:
        return self.paid_from_account_id is None

    @property
    def is_complete(self) -> bool:
        return not (self.needs_category or self.needs_paid_from)


@dataclass
class _Token:
    raw: str
    clean: str  # surrounding punctuation removed
    norm: str  # a-z0-9 only, for word matching
    role: str | None = None  # keyword, payment, date, currency, amount


def _tokenize(text: str) -> list[_Token]:
    tokens = []
    for raw in text.split():
        clean = raw.strip(_STRIP_CHARS)
        tokens.append(_Token(raw, clean, canonical_word(clean)))
    return tokens


def _find_phrases(tokens: list[_Token], phrases: Mapping[str, object]):
    """Non-overlapping matches of phrases on free tokens, longest phrase first.

    Yields (phrase, start, end). Ties in length go to the earlier position.
    """
    candidates = []
    norms = [t.norm if t.role is None else None for t in tokens]
    for phrase in phrases:
        words = phrase.split()
        n = len(words)
        for i in range(len(tokens) - n + 1):
            if norms[i:i + n] == words:
                candidates.append((-len(phrase), i, phrase, n))
    taken: set[int] = set()
    for _, start, phrase, n in sorted(candidates):
        span = set(range(start, start + n))
        if span & taken:
            continue
        taken |= span
        yield phrase, start, start + n


def match_keyword(text: str, rules: Mapping[str, int]) -> tuple[str, int] | None:
    """The winning (keyword, account_id) for a text, or None. Longest keyword wins."""
    tokens = _tokenize(text)
    for phrase, _, _ in _find_phrases(tokens, rules):
        return phrase, rules[phrase]
    return None


def _mark(tokens, start, end, role):
    for t in tokens[start:end]:
        t.role = role


def _parse_date_token(clean: str, today: date) -> date | None:
    try:
        if _ISO_DATE_RE.fullmatch(clean):
            return date.fromisoformat(clean)
        m = _DAY_FIRST_RE.fullmatch(clean)
        if m:
            day, month, year = int(m[1]), int(m[2]), m[3]
            if year is None:
                found = date(today.year, month, day)
                return found if found <= today else date(today.year - 1, month, day)
            return date(int(year) + (2000 if len(year) == 2 else 0), month, day)
    except ValueError:
        raise QuickAddError(f"“{clean}” isn't a real date") from None
    return None


def _date_phrases() -> dict[str, object]:
    phrases: dict[str, object] = dict(RELATIVE_DAYS)
    for name, weekday in WEEKDAYS.items():
        phrases[name] = ("weekday", weekday)
        phrases[f"last {name}"] = ("weekday", weekday)
    return phrases


_DATE_PHRASES = _date_phrases()


def _resolve_date_phrase(value, today: date) -> date:
    if isinstance(value, int):
        return today - timedelta(days=value)
    _, weekday = value
    back = (today.weekday() - weekday) % 7 or 7  # the most recent one before today
    return today - timedelta(days=back)


def _description(tokens: list[_Token]) -> str:
    kept = [t for t in tokens if t.role in (None, "keyword")]
    while kept and (kept[0].norm in FILLER_WORDS or not kept[0].norm):
        kept.pop(0)
    while kept and (kept[-1].norm in FILLER_WORDS or not kept[-1].norm):
        kept.pop()
    text = " ".join(t.clean or t.raw for t in kept)
    return text[:1].upper() + text[1:]


def parse_quick_add(
    text: str,
    *,
    today: date,
    rules: Mapping[str, int],
    payment_accounts: Mapping[str, int | None],
    default_paid_from: int | None,
) -> ParsedExpense:
    """Parse a quick-add sentence. Raises QuickAddError if it can't be understood.

    rules: canonical keyword -> expense account id.
    payment_accounts: payment phrase (vocab.PAYMENT_WORDS) -> account id, or None
        when that phrase's account doesn't exist.
    """
    if not isinstance(text, str) or not text.strip():
        raise QuickAddError("Type what you spent, like “spent 500 on dinner”.")
    tokens = _tokenize(text)

    # 1. Category: the longest keyword. Its words stay in the description.
    keyword = expense_account_id = None
    for phrase, start, end in _find_phrases(tokens, rules):
        keyword, expense_account_id = phrase, rules[phrase]
        _mark(tokens, start, end, "keyword")
        break

    # 2. Paid from: payment words override the default.
    payment_word, paid_from = None, default_paid_from
    found_payments = list(_find_phrases(tokens, payment_accounts))
    for phrase, start, end in found_payments:
        _mark(tokens, start, end, "payment")
    if found_payments:
        accounts = {payment_accounts[p] for p, _, _ in found_payments}
        words = [p for p, _, _ in found_payments]
        if len(accounts) > 1:
            raise QuickAddError(f"“{words[0]}” and “{words[1]}” mean different accounts; use one.")
        payment_word = words[0]
        paid_from = payment_accounts[payment_word]
        if paid_from is None:
            raise QuickAddError(
                f"“{payment_word}” means {PAYMENT_WORDS[payment_word]}, but there's no such "
                "asset or liability account."
            )

    # 3. Date: words like "yesterday", then written dates. Default today.
    dates = []
    for phrase, start, end in _find_phrases(tokens, _DATE_PHRASES):
        _mark(tokens, start, end, "date")
        dates.append(_resolve_date_phrase(_DATE_PHRASES[phrase], today))
    for t in tokens:
        if t.role is None:
            found = _parse_date_token(t.clean, today)
            if found is not None:
                t.role = "date"
                dates.append(found)
    if len(dates) > 1:
        raise QuickAddError("That has more than one date; give just one.")
    entry_date = dates[0] if dates else today
    if entry_date > today:
        raise QuickAddError(f"{entry_date.isoformat()} is in the future.")

    # 4. Amount: exactly one number, with optional ₹ / rs / /- around it.
    amounts = []
    for t in tokens:
        if t.role is not None:
            continue
        if t.norm in CURRENCY_WORDS or t.clean == RUPEE:
            t.role = "currency"
            continue
        m = _AMOUNT_RE.fullmatch(t.clean)
        if m:
            t.role = "amount"
            amounts.append((t.clean, parse_inr_amount(m["number"])))
        elif _NUMBERISH_RE.fullmatch(t.clean):
            raise QuickAddError(f"“{t.clean}” isn't a valid amount. Use digits like 500, 1,200 or 1,00,000.")
    if not amounts:
        raise QuickAddError("I couldn't find an amount. Include a number, like “uber 230”.")
    if len(amounts) > 1:
        shown = " and ".join(a for a, _ in amounts[:2])
        raise QuickAddError(f"That has more than one amount ({shown}); give just one.")
    amount = amounts[0][1]
    if amount <= 0:
        raise QuickAddError("The amount must be more than zero.")

    # 5. Description: what's left, with filler trimmed from both ends.
    description = _description(tokens)
    try:
        suggested = canonical_keyword(description) if description else ""
    except InvalidRuleError:
        suggested = ""

    return ParsedExpense(
        amount=amount,
        entry_date=entry_date,
        description=description,
        expense_account_id=expense_account_id,
        keyword=keyword,
        paid_from_account_id=paid_from,
        payment_word=payment_word,
        suggested_keyword=suggested,
    )


# --- database wrappers --------------------------------------------------------------

@dataclass(frozen=True)
class QuickAddContext:
    today: date
    rules: dict[str, int]
    payment_accounts: dict[str, int | None]
    default_paid_from: int | None


def payment_accounts(conn: sqlite3.Connection) -> dict[str, int | None]:
    """Each payment phrase -> its account id, or None if that account is missing or the wrong type."""
    resolved: dict[str, int | None] = {}
    for phrase, name in PAYMENT_WORDS.items():
        try:
            account = get_account_by_name(conn, name)
        except AccountNotFoundError:
            resolved[phrase] = None
            continue
        resolved[phrase] = account.id if account.type in PAID_FROM_TYPES else None
    return resolved


def load_context(conn: sqlite3.Connection, today: date | None = None) -> QuickAddContext:
    return QuickAddContext(
        today=entries._today() if today is None else today,
        rules=rules_map(conn, types=("expense",)),  # income rules come with income quick add
        payment_accounts=payment_accounts(conn),
        default_paid_from=get_default_paid_from(conn),
    )


def parse_for(conn: sqlite3.Connection, text: str, today: date | None = None) -> ParsedExpense:
    """parse_quick_add with the rules and settings from this ledger."""
    ctx = load_context(conn, today)
    return parse_quick_add(
        text,
        today=ctx.today,
        rules=ctx.rules,
        payment_accounts=ctx.payment_accounts,
        default_paid_from=ctx.default_paid_from,
    )


def record_expense(
    conn: sqlite3.Connection,
    *,
    amount: int,
    expense_account_id: int,
    paid_from_account_id: int,
    entry_date: date | str,
    description: str = "",
    remember_keyword: str | None = None,
) -> int:
    """Post an expense (debit the expense account, credit paid-from) via record_entry.

    If remember_keyword is given, the keyword rule is saved in the same
    transaction: both happen, or neither. Returns the new entry's id.
    """
    require_int_amount(amount)
    if amount <= 0:
        raise QuickAddError("The amount must be more than zero.")
    entry_date = entries.iso_date(entry_date)
    if entry_date > entries._today().isoformat():
        raise QuickAddError(f"{entry_date} is in the future.")
    with transaction(conn):
        expense = get_account(conn, expense_account_id)
        if expense.type != "expense":
            raise QuickAddError(f"{expense.name} isn't an expense account; choose a category.")
        paid_from = get_account(conn, paid_from_account_id)
        if paid_from.type not in PAID_FROM_TYPES:
            raise QuickAddError(f"{paid_from.name} isn't an asset or liability account; choose where the money came from.")
        if remember_keyword and remember_keyword.strip():
            add_rule(conn, remember_keyword, expense.id)
        description = description.strip() if isinstance(description, str) else ""
        return record_entry(
            conn,
            entry_date,
            description or expense.name,
            [Line(expense.id, debit=amount), Line(paid_from.id, credit=amount)],
        )
