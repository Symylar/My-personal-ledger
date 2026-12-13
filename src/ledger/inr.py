"""Indian rupee amounts: ₹ display with Indian digit grouping, and parsing that accepts it.

A thin layer over ledger.money. Amounts stay integers in paise (minor units);
nothing here uses floats. Parsing normalises the text and then hands off to
parse_amount, so the core's amount rules apply unchanged.
"""

import re

from ledger.errors import InvalidAmountError
from ledger.money import MINOR_UNITS, parse_amount, require_int_amount

RUPEE = "₹"

# 1,00,000 / 12,34,567.50: groups of two, then a final group of three.
_INDIAN_GROUPED_RE = re.compile(r"^-?\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d{1,2})?$")


def parse_inr_amount(text: str) -> int:
    """Parse amount text into paise.

    Accepts plain digits (100000), Western grouping (100,000), Indian
    grouping (1,00,000), up to 2 decimals, and an optional leading ₹.
    """
    if not isinstance(text, str):
        raise InvalidAmountError(f"amount must be text, got {type(text).__name__}")
    cleaned = text.strip()
    if cleaned.startswith(RUPEE):
        cleaned = cleaned[len(RUPEE):].lstrip()
    if _INDIAN_GROUPED_RE.fullmatch(cleaned):
        cleaned = cleaned.replace(",", "")
    try:
        return parse_amount(cleaned)
    except InvalidAmountError:
        raise InvalidAmountError(
            f"{text!r} is not a valid amount (use digits with up to 2 decimal places, "
            "like 54.20 or 1,00,000)"
        ) from None


def group_indian(whole: int) -> str:
    """12345678 -> '1,23,45,678' (last three digits, then pairs)."""
    digits = str(whole)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    return re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head) + "," + tail


def format_inr(minor: int, *, symbol: bool = True) -> str:
    """10000000 -> '₹1,00,000.00'; -50000 -> '-₹500.00'. symbol=False drops the ₹."""
    require_int_amount(minor)
    sign = "-" if minor < 0 else ""
    whole, paise = divmod(abs(minor), MINOR_UNITS)
    return f"{sign}{RUPEE if symbol else ''}{group_indian(whole)}.{paise:02d}"
