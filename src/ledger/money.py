"""Amounts are integers in minor units (cents). Never floats.

parse_amount turns user text into minor units; format_amount does the
reverse. Both work through Decimal/int arithmetic only.
"""

import re
from decimal import Decimal

from ledger.errors import InvalidAmountError

MINOR_UNITS = 100  # single currency, 2 decimal places

# "1234", "1234.5", "1234.56", "1,234.56" (commas only in correct groups)
_AMOUNT_RE = re.compile(r"^-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?$")


def is_int_amount(value: object) -> bool:
    """True for real ints. bool is excluded: True is an int subclass in Python."""
    return isinstance(value, int) and not isinstance(value, bool)


def require_int_amount(value: object, what: str = "amount") -> int:
    if not is_int_amount(value):
        raise InvalidAmountError(
            f"{what} must be an integer number of minor units, got {value!r}"
        )
    return value


def parse_amount(text: str) -> int:
    """Parse "12.34" into 1234. At most 2 decimal places; commas allowed as grouping."""
    if not isinstance(text, str):
        raise InvalidAmountError(f"amount must be text, got {type(text).__name__}")
    cleaned = text.strip()
    if not _AMOUNT_RE.fullmatch(cleaned):
        raise InvalidAmountError(
            f"{text!r} is not a valid amount (use digits with up to 2 decimal places)"
        )
    minor = Decimal(cleaned.replace(",", "")) * MINOR_UNITS
    return int(minor)  # exact: the pattern allows at most 2 decimal places


def format_amount(minor: int, *, thousands: bool = False) -> str:
    """Format 1234 as "12.34" (or "1,234.56" style with thousands=True)."""
    require_int_amount(minor)
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(minor), MINOR_UNITS)
    whole_text = f"{whole:,}" if thousands else str(whole)
    return f"{sign}{whole_text}.{cents:02d}"
