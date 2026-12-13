"""Errors raised by the expense tracker. All are LedgerErrors, like the core's."""

from ledger.errors import LedgerError


class InvalidRuleError(LedgerError):
    """A keyword rule is not acceptable (bad keyword, duplicate, not an expense account)."""


class RuleNotFoundError(LedgerError):
    """No keyword rule has the given id."""


class InvalidSettingError(LedgerError):
    """A setting value is not acceptable (e.g. paid-from account of the wrong type)."""


class QuickAddError(LedgerError):
    """A quick-add sentence can't be turned into an expense (no amount, two dates, ...)."""


class InvalidMonthError(LedgerError):
    """A month is not valid YYYY-MM text."""
