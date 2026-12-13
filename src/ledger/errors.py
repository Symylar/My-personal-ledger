"""Exceptions raised by the ledger library.

Every error the library raises on purpose is a LedgerError, so callers
(such as the web layer) can catch one base class.
"""


class LedgerError(Exception):
    """Base class for all ledger errors."""


class InvalidAmountError(LedgerError):
    """An amount is not a valid whole number of minor units (or valid text)."""


class InvalidAccountError(LedgerError):
    """An account name or type is not acceptable (empty, duplicate, unknown type)."""


class AccountNotFoundError(LedgerError):
    """No account has the given id."""


class InvalidEntryError(LedgerError):
    """A journal entry or line is malformed (bad date, empty description, bad line)."""


class EntryNotFoundError(LedgerError):
    """No journal entry has the given id."""


class PostedEntryImmutableError(LedgerError):
    """Posted entries can never be edited, re-posted or deleted."""


class UnbalancedEntryError(InvalidEntryError):
    """Total debits and total credits differ, so the entry cannot be posted."""

    def __init__(self, debits: int, credits: int):
        from ledger.money import format_amount  # local import: money imports errors

        self.debits = debits
        self.credits = credits
        super().__init__(
            f"debits {format_amount(debits, thousands=True)} ≠ "
            f"credits {format_amount(credits, thousands=True)} "
            f"(difference {format_amount(abs(debits - credits), thousands=True)})"
        )


class EntryNotPostedError(LedgerError):
    """The action needs a posted entry (e.g. reversing), but the entry is a draft."""


class AlreadyReversedError(LedgerError):
    """The entry has already been reversed; an entry can be reversed only once."""
