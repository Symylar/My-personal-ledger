import pytest

from ledger.db import connect, init_schema


@pytest.fixture
def conn():
    """A fresh in-memory ledger database for each test."""
    c = connect(":memory:")
    init_schema(c)
    yield c
    c.close()
