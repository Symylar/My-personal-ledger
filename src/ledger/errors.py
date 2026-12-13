"""Exceptions raised by the ledger library.

Every error the library raises on purpose is a LedgerError, so callers
(such as the web layer) can catch one base class.
"""


class LedgerError(Exception):
    """Base class for all ledger errors."""
